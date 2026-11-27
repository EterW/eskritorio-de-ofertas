"""Cliente do Ollama limitado ao computador local."""

from __future__ import annotations

import json
import logging
from typing import Any, Sequence

import httpx
from pydantic import ValidationError

from .schemas import DirectorReply

logger = logging.getLogger(__name__)


class OllamaError(RuntimeError):
    """Erro de comunicação ou formato do Ollama."""


class OllamaClient:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434/api",
        timeout_seconds: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout_seconds = timeout_seconds
        self._transport = transport

    def _assert_local(self) -> None:
        allowed = {"127.0.0.1", "localhost", "::1"}
        host = self.base_url.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0]
        if host not in allowed:
            raise OllamaError("Por privacidade, somente Ollama em localhost é permitido.")

    async def list_models(self) -> list[str]:
        self._assert_local()
        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(min(self.timeout_seconds, 3.0)), transport=self._transport
            ) as client:
                response = await client.get(f"{self.base_url}/tags")
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise OllamaError(f"Ollama indisponível: {exc}") from exc
        models = payload.get("models", []) if isinstance(payload, dict) else []
        names: list[str] = []
        for model in models:
            if isinstance(model, dict) and isinstance(model.get("name"), str):
                names.append(model["name"])
        return names

    async def chat_json(
        self,
        model: str,
        messages: Sequence[dict[str, str]],
        *,
        max_attempts: int = 2,
        json_schema: dict[str, Any] | None = None,
    ) -> DirectorReply:
        self._assert_local()
        conversation = [dict(message) for message in messages]
        last_error: Exception | None = None

        # Build format parameter: JSON schema if provided, else "json"
        format_param: dict[str, Any] | str = "json"
        if json_schema is not None:
            format_param = json_schema

        for attempt in range(max_attempts):
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(self.timeout_seconds), transport=self._transport
                ) as client:
                    request_body = {
                        "model": model,
                        "messages": conversation,
                        "stream": False,
                        "format": format_param,
                        "options": {"temperature": 0.25},
                    }
                    logger.debug("Ollama request: model=%s format=%s", model, type(format_param).__name__)
                    response = await client.post(
                        f"{self.base_url}/chat",
                        json=request_body,
                    )
                    response.raise_for_status()
                    payload = response.json()
                    logger.debug("Ollama response status=%s", response.status_code)
                raw_content = payload.get("message", {}).get("content", "")
                logger.debug("Ollama raw content: %s", raw_content[:200])
                if not isinstance(raw_content, str):
                    raise OllamaError("O Ollama não devolveu texto JSON.")
                return self._parse_reply(raw_content)
            except (httpx.HTTPError, ValueError, ValidationError, OllamaError) as exc:
                last_error = exc
                logger.warning("Resposta inválida do Ollama (tentativa %s): %s", attempt + 1, exc)
                conversation = conversation + [
                    {
                        "role": "system",
                        "content": (
                            "A resposta anterior não foi JSON válido no schema solicitado. "
                            "Responda somente com {\"resposta\":\"...\",\"acao\":\"...\",\"fase\":1}."
                        ),
                    }
                ]
        raise OllamaError(f"Resposta inválida após {max_attempts} tentativas: {last_error}")

    async def chat_json_livre(
        self,
        model: str,
        messages: Sequence[dict[str, str]],
        *,
        json_schema: dict[str, Any],
        max_attempts: int = 2,
    ) -> dict[str, Any]:
        """Como ``chat_json``, mas para qualquer schema (não só o do Diretor).

        Confere que a resposta é um objeto JSON com as chaves obrigatórias do schema.
        """
        self._assert_local()
        conversation = [dict(message) for message in messages]
        obrigatorias = [str(k) for k in json_schema.get("required", [])]
        last_error: Exception | None = None
        for attempt in range(max_attempts):
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(self.timeout_seconds), transport=self._transport
                ) as client:
                    response = await client.post(
                        f"{self.base_url}/chat",
                        json={"model": model, "messages": conversation, "stream": False, "format": json_schema,
                              "options": {"temperature": 0.25}},
                    )
                    response.raise_for_status()
                    raw_content = response.json().get("message", {}).get("content", "")
                if not isinstance(raw_content, str):
                    raise OllamaError("O Ollama não devolveu texto JSON.")
                payload = self._parse_object(raw_content)
                faltando = [k for k in obrigatorias if k not in payload]
                if faltando:
                    raise OllamaError(f"faltou {', '.join(faltando)} na resposta")
                return payload
            except (httpx.HTTPError, ValueError, OllamaError) as exc:
                last_error = exc
                logger.warning("Resposta inválida do Ollama (tentativa %s): %s", attempt + 1, exc)
                conversation = conversation + [{
                    "role": "system",
                    "content": "A resposta anterior não seguiu o JSON pedido. Responda só com um objeto JSON com: "
                               + ", ".join(obrigatorias) + ".",
                }]
        raise OllamaError(f"Resposta inválida após {max_attempts} tentativas: {last_error}")

    @staticmethod
    def _parse_object(raw_content: str) -> dict[str, Any]:
        cleaned = raw_content.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:]
        try:
            payload: Any = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise OllamaError("A IA não devolveu JSON válido.") from exc
        if not isinstance(payload, dict):
            raise OllamaError("A IA devolveu um tipo JSON inesperado.")
        return payload

    @staticmethod
    def _parse_reply(raw_content: str) -> DirectorReply:
        cleaned = raw_content.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:]
        try:
            payload: Any = json.loads(cleaned)
        except json.JSONDecodeError as exc:
            raise OllamaError("A IA não devolveu JSON válido.") from exc
        if not isinstance(payload, dict):
            raise OllamaError("A IA devolveu um tipo JSON inesperado.")
        return DirectorReply.model_validate(payload)
