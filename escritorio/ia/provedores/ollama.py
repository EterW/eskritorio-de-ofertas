"""Provedor Ollama — adapta o cliente local existente ao contrato ProvedorIA.

É o GRATUITO local, último recurso na ordem de fallback.
Privacidade total: nunca sai do computador.
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from typing import Any

import httpx

from .base import (
    ProvedorIndisponivel,
    ProvedorIA,
    RespostaIA,
    StatusProvedor,
)
from ..client import OllamaClient, OllamaError
from ..schemas import DirectorReply

CAMPOS_DIRETOR = {"resposta", "acao", "fase"}


def _schema_do_diretor(json_schema: dict[str, Any] | None) -> bool:
    """Sem schema ou com o schema do chat do Diretor: usa o caminho validado por ``DirectorReply``."""
    return json_schema is None or CAMPOS_DIRETOR <= set(json_schema.get("required", []))

logger = logging.getLogger(__name__)


class OllamaProvedor(ProvedorIA):
    id = "ollama"
    nome_exibicao = "Ollama (local)"
    categoria = "gratuito_local"

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434/api",
        timeout_seconds: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
        selected_model: str = "",
    ) -> None:
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self._transport = transport
        self._client: OllamaClient | None = None
        self._selected_model = selected_model
        self._recomendado = ""
        self._verify_interval = 30.0  # segundos
        self._last_verify: datetime | None = None
        self._verify_cache: StatusProvedor | None = None

    @property
    def client(self) -> OllamaClient:
        if self._client is None:
            self._client = OllamaClient(
                base_url=self.base_url,
                timeout_seconds=self.timeout_seconds,
                transport=self._transport,
            )
        return self._client

    def set_model(self, model: str, recomendado: str = "") -> None:
        """Atualiza o modelo selecionado (chamado pelo DirectorService após inicialização)."""
        self._selected_model = model
        if recomendado:
            self._recomendado = recomendado
        self._verify_cache = None

    @property
    def modelo(self) -> str:
        return self._selected_model

    def _escolher_instalado(self, installed: list[str]) -> str:
        """Modelo instalado preferido: o recomendado (nome exato ou variante) ou o primeiro."""
        if self._recomendado:
            for nome in installed:
                if nome == self._recomendado or nome.startswith(self._recomendado + "-"):
                    return nome
        return installed[0]

    async def responder(
        self,
        mensagens: list[dict[str, str]],
        *,
        sistema: str,
        max_tokens: int,
        json_schema: dict[str, Any] | None = None,
        timeout: float = 60,
    ) -> RespostaIA:
        if not self._selected_model:
            raise ProvedorIndisponivel("Nenhum modelo Ollama selecionado")

        # Converter mensagens para formato Ollama
        conversation = [{"role": "system", "content": sistema}] + [dict(m) for m in mensagens]

        start = time.perf_counter()
        if not _schema_do_diretor(json_schema):
            # Outras tarefas (análise de oferta, conversas): respeita o schema pedido.
            try:
                dados = await self.client.chat_json_livre(
                    self._selected_model, conversation, json_schema=json_schema or {"type": "object"},
                )
            except OllamaError as exc:
                raise ProvedorIndisponivel(f"Ollama erro: {exc}") from exc
            texto = json.dumps(dados, ensure_ascii=False)
            return RespostaIA(
                texto=texto,
                provedor=self.id,
                modelo=self._selected_model,
                latencia_ms=int((time.perf_counter() - start) * 1000),
                tokens_entrada=sum(len(m["content"]) for m in conversation) // 4,
                tokens_saida=len(texto) // 4,
                custo_unidades=0.0,
            )
        try:
            reply: DirectorReply = await self.client.chat_json(
                self._selected_model,
                conversation,
                max_attempts=2,
                json_schema=json_schema,
            )
        except OllamaError as exc:
            raise ProvedorIndisponivel(f"Ollama erro: {exc}") from exc

        latencia_ms = int((time.perf_counter() - start) * 1000)

        # Ollama não devolve usage tokens nem headers de limite
        # Tokens são estimados grosseiramente
        # Serializa o DirectorReply de volta para JSON para o DirectorService poder validar
        import json as _json
        texto_json = _json.dumps(
            {"resposta": reply.resposta, "acao": reply.acao, "fase": reply.fase},
            ensure_ascii=False,
        )
        tokens_entrada = sum(len(m["content"]) for m in conversation) // 4
        tokens_saida = len(reply.resposta) // 4

        return RespostaIA(
            texto=texto_json,
            provedor=self.id,
            modelo=self._selected_model,
            latencia_ms=latencia_ms,
            tokens_entrada=tokens_entrada,
            tokens_saida=tokens_saida,
            custo_unidades=0.0,  # Gratuito
            headers_limite={},
        )

    async def verificar(self) -> StatusProvedor:
        agora = datetime.now()

        # Cache de 30 segundos
        if self._last_verify and self._verify_cache:
            if (agora - self._last_verify).total_seconds() < self._verify_interval:
                return self._verify_cache

        start = time.perf_counter()
        try:
            installed = await self.client.list_models()
            latencia_ms = int((time.perf_counter() - start) * 1000)

            pull = self._recomendado or "qwen3:4b"
            if not installed:
                status = StatusProvedor(
                    online=False,
                    motivo=f"nenhum modelo instalado (rode: ollama pull {pull})",
                    latencia_ms=latencia_ms,
                    modelo="",
                )
            elif self._selected_model and self._selected_model not in installed:
                status = StatusProvedor(
                    online=False,
                    motivo=(
                        f"modelo {self._selected_model} não instalado "
                        f"(rode: ollama pull {self._selected_model})"
                    ),
                    latencia_ms=latencia_ms,
                    modelo=self._selected_model,
                )
            else:
                if not self._selected_model:
                    # Ollama aberto depois do app: escolhe um modelo instalado agora.
                    self._selected_model = self._escolher_instalado(installed)
                    logger.info("Ollama: modelo escolhido automaticamente: %s", self._selected_model)
                status = StatusProvedor(
                    online=True,
                    motivo="OK",
                    latencia_ms=latencia_ms,
                    modelo=self._selected_model,
                )
        except OllamaError as exc:
            latencia_ms = int((time.perf_counter() - start) * 1000)
            texto = str(exc)
            status = StatusProvedor(
                online=False,
                motivo="não está rodando (abra o Ollama)" if "indisponível" in texto else texto,
                latencia_ms=latencia_ms,
                modelo=self._selected_model or "",
            )
        except Exception as exc:
            logger.exception("Erro inesperado ao verificar o Ollama")
            latencia_ms = int((time.perf_counter() - start) * 1000)
            status = StatusProvedor(
                online=False,
                motivo=f"Erro inesperado: {exc}",
                latencia_ms=latencia_ms,
                modelo=self._selected_model or "",
            )

        self._last_verify = agora
        self._verify_cache = status
        return status
