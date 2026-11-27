"""Provedor Groq — API compatível com OpenAI.

Doc: https://console.groq.com/docs/api-reference
Endpoint: POST https://api.groq.com/openai/v1/chat/completions
Auth: Authorization: Bearer GROQ_API_KEY

Headers de limite (conferidos em 2026-11-25):
- x-ratelimit-limit-requests: limite de requisições
- x-ratelimit-remaining-requests: requisições restantes
- x-ratelimit-limit-tokens: limite de tokens
- x-ratelimit-remaining-tokens: tokens restantes
- x-ratelimit-reset-requests: tempo para reset (ex: "10s")
- x-ratelimit-reset-tokens: tempo para reset de tokens
- retry-after: segundos para retry (em 429)

Modelos ativos na Groq (conferidos em 2026-11-25):
- llama-3.3-70b-versatile
- llama-3.1-70b-versatile
- llama-3.1-8b-instant
- gemma2-9b-it
- mixtral-8x7b-32768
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

DEFAULT_MODEL = "llama-3.3-70b-versatile"  # Modelo padrão válido (conferido 2026-11-25)
API_URL = "https://api.groq.com/openai/v1/chat/completions"


@dataclass(slots=True)
class _GroqHeaders:
    """Headers de rate limit extraídos da resposta."""
    limit_requests: int | None = None
    remaining_requests: int | None = None
    limit_tokens: int | None = None
    remaining_tokens: int | None = None
    reset_requests: str | None = None
    reset_tokens: str | None = None
    retry_after: float | None = None

    @classmethod
    def from_response(cls, headers: httpx.Headers) -> "_GroqHeaders":
        return cls(
            limit_requests=_parse_int(headers.get("x-ratelimit-limit-requests")),
            remaining_requests=_parse_int(headers.get("x-ratelimit-remaining-requests")),
            limit_tokens=_parse_int(headers.get("x-ratelimit-limit-tokens")),
            remaining_tokens=_parse_int(headers.get("x-ratelimit-remaining-tokens")),
            reset_requests=headers.get("x-ratelimit-reset-requests"),
            reset_tokens=headers.get("x-ratelimit-reset-tokens"),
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
    """Converte string de reset (ex: '10s', '1m') para datetime."""
    if not reset_str:
        return None
    try:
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


class GroqProvedor(ProvedorIA):
    id = "groq"
    nome_exibicao = "Groq"
    categoria = "credito_api"

    def __init__(
        self,
        api_key: str | None = None,
        modelo: str = DEFAULT_MODEL,
        timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key or os.getenv("GROQ_API_KEY", "")
        self.modelo = modelo
        self.timeout = timeout
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self.timeout, connect=5.0),
                transport=self._transport,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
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
        if not self.api_key:
            raise ProvedorIndisponivel("GROQ_API_KEY não configurada")

        payload = self._build_payload(mensagens, sistema, max_tokens, json_schema)
        start = time.perf_counter()

        try:
            response = await self._get_client().post(
                API_URL,
                json=payload,
                timeout=timeout,
            )
        except httpx.TimeoutException as exc:
            raise ProvedorIndisponivel(f"Timeout ao chamar Groq: {exc}") from exc
        except httpx.RequestError as exc:
            raise ProvedorIndisponivel(f"Erro de conexão com Groq: {exc}") from exc

        latencia_ms = int((time.perf_counter() - start) * 1000)
        headers_limite = _GroqHeaders.from_response(response.headers)

        # Tratamento de erros HTTP
        if response.status_code == 401:
            raise ProvedorIndisponivel("Chave Groq inválida ou expirada (401)")
        if response.status_code == 403:
            raise ProvedorIndisponivel("Acesso negado pela Groq (403)")

        if response.status_code == 429:
            reset_em = _parse_reset_to_datetime(headers_limite.reset_requests)
            if reset_em is None and headers_limite.retry_after:
                reset_em = datetime.now() + timedelta(seconds=headers_limite.retry_after)
            raise LimiteAtingido(
                f"Limite de taxa Groq atingido (429). Reset em: {headers_limite.reset_requests}",
                reset_em=reset_em,
            )

        if response.status_code >= 400:
            # Verificar se é erro de crédito/cota
            try:
                error_data = response.json()
                error_msg = error_data.get("error", {}).get("message", "")
                if "quota" in error_msg.lower() or "billing" in error_msg.lower() or "credit" in error_msg.lower():
                    raise CreditoEsgotado(f"Crédito Groq esgotado: {error_msg}")
            except (json.JSONDecodeError, KeyError):
                pass
            raise ProvedorIndisponivel(f"Groq erro {response.status_code}: {response.text[:200]}")

        try:
            data = response.json()
        except json.JSONDecodeError as exc:
            raise RespostaInvalida("Groq não devolveu JSON válido") from exc

        return self._parse_response(data, latencia_ms, headers_limite.to_dict())

    def _build_payload(
        self,
        mensagens: list[dict[str, str]],
        sistema: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None,
    ) -> dict[str, Any]:
        messages = [{"role": "system", "content": sistema}] + mensagens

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

        return payload

    def _parse_response(
        self,
        data: dict[str, Any],
        latencia_ms: int,
        headers_limite: dict[str, str],
    ) -> RespostaIA:
        choices = data.get("choices", [])
        if not choices:
            raise RespostaInvalida("Groq não devolveu choices")

        message = choices[0].get("message", {})
        content = message.get("content", "")
        if not content:
            raise RespostaInvalida("Conteúdo vazio na resposta Groq")

        usage = data.get("usage", {})
        tokens_in = usage.get("prompt_tokens", 0)
        tokens_out = usage.get("completion_tokens", 0)

        # Custo estimado em "requisições" (1 por chamada)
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
        if not self.api_key:
            return StatusProvedor(
                online=False,
                motivo="GROQ_API_KEY não configurada",
                latencia_ms=0,
                modelo=self.modelo,
            )

        start = time.perf_counter()
        try:
            # Usa models.list para verificação leve
            response = await self._get_client().get(
                "https://api.groq.com/openai/v1/models",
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
                    motivo="Chave inválida",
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
