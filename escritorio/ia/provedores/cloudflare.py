"""Provedor Cloudflare Workers AI.

Doc: https://developers.cloudflare.com/workers-ai/
Endpoints (conferidos em 2026-11-25):
- OpenAI-compatível: POST https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/v1/chat/completions
- Workers AI nativo: POST https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{modelo}

Auth: Authorization: Bearer CLOUDFLARE_API_TOKEN
Requer: CLOUDFLARE_ACCOUNT_ID

A Cloudflare Workers AI usa cota de "neurons" por dia.
A API nativa NÃO devolve o saldo restante nos headers (conferido 2026-11-25).
Portanto, o consumo é ESTIMADO localmente (ver carteira.py FASE 2).
O endpoint compatível com OpenAI pode devolver headers de uso, mas não é garantido.

Modelos recomendados (conferidos 2026-11-25):
- @cf/meta/llama-3.3-70b-instruct-fp8-fast
- @cf/meta/llama-3.1-8b-instruct-fp8
- @cf/meta/llama-3.2-11b-vision-instruct
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import httpx

from .base import (
    CreditoEsgotado,
    LimiteAtingido,
    ProvedorIndisponivel,
    ProvedorIA,
    RespostaIA,
    RespostaInvalida,
    StatusProvedor,
)

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"  # Modelo padrão (conferido 2026-11-25)


@dataclass(slots=True)
class _CFHeaders:
    """Headers de rate limit extraídos (se disponíveis)."""
    remaining: int | None = None
    limit: int | None = None
    reset: str | None = None
    retry_after: float | None = None

    @classmethod
    def from_response(cls, headers: httpx.Headers) -> "_CFHeaders":
        # Cloudflare pode não devolver headers de limite padronizados
        return cls(
            remaining=_parse_int(headers.get("cf-ratelimit-remaining")),
            limit=_parse_int(headers.get("cf-ratelimit-limit")),
            reset=headers.get("cf-ratelimit-reset"),
            retry_after=_parse_float(headers.get("retry-after")),
        )

    def to_dict(self) -> dict[str, str]:
        return {k: str(v) for k, v in self.__dict__.items() if v is not None}


def _parse_int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except (ValueError, TypeError):
        return None


def _parse_float(value: str | None) -> float | None:
    try:
        return float(value) if value is not None else None
    except (ValueError, TypeError):
        return None


def _parse_reset_to_datetime(reset_str: str | None) -> datetime | None:
    if not reset_str:
        return None
    try:
        # Cloudflare pode usar timestamp Unix ou duração
        if reset_str.isdigit() and len(reset_str) >= 10:
            # Timestamp Unix
            return datetime.fromtimestamp(int(reset_str))
        if reset_str.endswith("s"):
            seconds = float(reset_str[:-1])
        elif reset_str.endswith("m"):
            seconds = float(reset_str[:-1]) * 60
        elif reset_str.endswith("h"):
            seconds = float(reset_str[:-1]) * 3600
        else:
            seconds = float(reset_str)
        return datetime.now() + timedelta(seconds=seconds)
    except (ValueError, TypeError):
        return None


class CloudflareProvedor(ProvedorIA):
    id = "cloudflare"
    nome_exibicao = "Cloudflare Workers AI"
    categoria = "credito_api"

    def __init__(
        self,
        account_id: str | None = None,
        api_token: str | None = None,
        modelo: str = DEFAULT_MODEL,
        timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
        use_openai_compatible: bool = True,
    ) -> None:
        self.account_id = account_id or os.getenv("CLOUDFLARE_ACCOUNT_ID", "")
        self.api_token = api_token or os.getenv("CLOUDFLARE_API_TOKEN", "")
        self.modelo = modelo
        self.timeout = timeout
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self.use_openai_compatible = use_openai_compatible

    def _get_base_url(self) -> str:
        if self.use_openai_compatible:
            return f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}/ai/v1"
        return f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}/ai"

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=5.0),
                transport=self._transport,
                headers={
                    "Authorization": f"Bearer {self.api_token}",
                    "Content-Type": "application/json",
                },
            )
        return self._client

    async def aclose(self) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    async def responder(
        self,
        mensagens: list[dict[str, str]],
        *,
        sistema: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None = None,
        timeout: float = 60,
    ) -> RespostaIA:
        if not self.account_id or not self.api_token:
            raise ProvedorIndisponivel("CLOUDFLARE_ACCOUNT_ID ou CLOUDFLARE_API_TOKEN não configurados")

        payload = self._build_payload(mensagens, sistema, max_tokens, json_schema)
        start = time.perf_counter()
        url = self._get_endpoint_url()

        try:
            response = await self._get_client().post(
                url,
                json=payload,
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise ProvedorIndisponivel(f"Timeout ao chamar Cloudflare: {exc}") from exc
        except httpx.RequestError as exc:
            raise ProvedorIndisponivel(f"Erro de conexão com Cloudflare: {exc}") from exc

        latencia_ms = int((time.perf_counter() - start) * 1000)
        headers_limite = _CFHeaders.from_response(response.headers)

        if response.status_code == 401:
            raise ProvedorIndisponivel("Token Cloudflare inválido ou expirado (401)")
        if response.status_code == 403:
            raise ProvedorIndisponivel("Acesso negado Cloudflare (403) - verifique permissões do token")

        if response.status_code == 429:
            reset_em = _parse_reset_to_datetime(headers_limite.reset)
            if reset_em is None and headers_limite.retry_after:
                reset_em = datetime.now() + timedelta(seconds=headers_limite.retry_after)
            raise LimiteAtingido(
                "Limite de taxa Cloudflare atingido (429)",
                reset_em=reset_em,
            )

        if response.status_code >= 400:
            try:
                error_data = response.json()
                errors = error_data.get("errors", [])
                error_msg = errors[0].get("message", "") if errors else str(error_data)
                if "quota" in error_msg.lower() or "limit" in error_msg.lower() or "billing" in error_msg.lower():
                    raise CreditoEsgotado(f"Cota Cloudflare esgotada: {error_msg}")
            except (json.JSONDecodeError, KeyError):
                pass
            raise ProvedorIndisponivel(f"Cloudflare erro {response.status_code}: {response.text[:200]}")

        try:
            data = response.json()
        except json.JSONDecodeError as exc:
            raise RespostaInvalida("Cloudflare não devolveu JSON válido") from exc

        return self._parse_response(data, latencia_ms, headers_limite.to_dict())

    def _get_endpoint_url(self) -> str:
        if self.use_openai_compatible:
            return f"{self._get_base_url()}/chat/completions"
        return f"{self._get_base_url()}/run/{self.modelo}"

    def _build_payload(
        self,
        mensagens: list[dict[str, str]],
        sistema: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None,
    ) -> dict[str, Any]:
        messages = [{"role": "system", "content": sistema}] + mensagens

        if self.use_openai_compatible:
            payload = {
                "model": self.modelo,
                "messages": messages,
                "temperature": 0.25,
                "max_tokens": max_tokens,
                "stream": False,
            }
            if json_schema:
                payload["response_format"] = {
                    "type": "json_schema",
                    "json_schema": {"name": "resposta", "schema": json_schema, "strict": True},
                }
            else:
                payload["response_format"] = {"type": "json_object"}
        else:
            # Workers AI nativo: formato simplificado
            payload = {
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": 0.25,
            }
            # Nativo não suporta response_format estruturado
            if json_schema:
                # Injetar instrução no system prompt
                messages[0]["content"] += f"\n\nResponda SOMENTE com JSON válido conforme: {json.dumps(json_schema)}"

        return payload

    def _parse_response(
        self,
        data: dict[str, Any],
        latencia_ms: int,
        headers_limite: dict[str, str],
    ) -> RespostaIA:
        if self.use_openai_compatible:
            # Formato OpenAI-compatível
            result = data.get("result", data)
            choices = result.get("choices", [])
            if not choices:
                raise RespostaInvalida("Cloudflare não devolveu choices")
            message = choices[0].get("message", {})
            content = message.get("content", "")
            if not content:
                raise RespostaInvalida("Conteúdo vazio na resposta Cloudflare")

            usage = result.get("usage", {})
            tokens_in = usage.get("prompt_tokens", 0)
            tokens_out = usage.get("completion_tokens", 0)
        else:
            # Formato nativo Workers AI
            result = data.get("result", data)
            content = result.get("response", "") or result.get("text", "")
            if not content:
                raise RespostaInvalida("Conteúdo vazio na resposta Cloudflare (nativo)")

            # Workers AI nativo não devolve usage confiável
            tokens_in = 0
            tokens_out = 0

        # Custo estimado em "neurons" (1 por chamada; valor real depende do modelo)
        # NOTA: A API não devolve o consumo real de neurons.
        # A carteira (FASE 2) usará ESTIMATIVA baseada em tokens ou chamadas.
        custo = 1.0

        return RespostaIA(
            texto=content,
            provedor=self.id,
            modelo=self.modelo,
            latencia_ms=latencia_ms,
            tokens_entrada=tokens_in,
            tokens_saida=tokens_out,
            custo_unidades=custo,
            headers_limite=headers_limite,
        )

    async def verificar(self) -> StatusProvedor:
        if not self.account_id or not self.api_token:
            return StatusProvedor(
                online=False,
                motivo="Credenciais Cloudflare não configuradas",
                latencia_ms=0,
                modelo=self.modelo,
            )

        start = time.perf_counter()
        try:
            # Verificação leve: list models ou account info
            response = await self._get_client().get(
                f"https://api.cloudflare.com/client/v4/accounts/{self.account_id}",
                timeout=5.0,
            )
            latencia_ms = int((time.perf_counter() - start) * 1000)
            if response.status_code == 200:
                return StatusProvedor(
                    online=True,
                    motivo="OK",
                    latencia_ms=latencia_ms,
                    modelo=self.modelo,
                )
            if response.status_code in (401, 403):
                return StatusProvedor(
                    online=False,
                    motivo="Credenciais inválidas",
                    latencia_ms=latencia_ms,
                    modelo=self.modelo,
                )
            return StatusProvedor(
                online=False,
                motivo=f"HTTP {response.status_code}",
                latencia_ms=latencia_ms,
                modelo=self.modelo,
            )
        except httpx.RequestError as exc:
            latencia_ms = int((time.perf_counter() - start) * 1000)
            return StatusProvedor(
                online=False,
                motivo=f"Erro de conexão: {exc}",
                latencia_ms=latencia_ms,
                modelo=self.modelo,
            )
