from __future__ import annotations

import httpx
import pytest

from escritorio.ia.client import OllamaClient, OllamaError


def test_ollama_parses_valid_json():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/chat"
        return httpx.Response(200, json={"message": {"content": '{"resposta":"ok","acao":"T","fase":1}'}})

    client = OllamaClient(transport=httpx.MockTransport(handler))
    reply = __import__("asyncio").run(client.chat_json("modelo", [{"role": "user", "content": "oi"}]))
    assert reply.resposta == "ok"


def test_ollama_retries_invalid_json():
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] == 1:
            return httpx.Response(200, json={"message": {"content": "não é json"}})
        return httpx.Response(200, json={"message": {"content": '{"resposta":"ok","acao":"T","fase":1}'}})

    client = OllamaClient(transport=httpx.MockTransport(handler))
    reply = __import__("asyncio").run(client.chat_json("modelo", [{"role": "user", "content": "oi"}]))
    assert reply.resposta == "ok"
    assert calls["count"] == 2


def test_ollama_rejects_remote_host():
    client = OllamaClient(base_url="http://example.com/api")
    with pytest.raises(OllamaError):
        __import__("asyncio").run(client.list_models())
