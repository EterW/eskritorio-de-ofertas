"""Testes da integração do agente NSI no orquestrador.

O comando ``NSI <url>`` no chat:

* não passa pelo LLM (é determinístico);
* roda o pipeline fora da thread da interface;
* emite evento de progresso por etapa;
* grava o relatório em ``settings.reports_dir / "ofertas"``;
* devolve erro como dado, nunca como exceção solta.
"""

from __future__ import annotations

import queue
import time
from pathlib import Path

import httpx
import pytest

from escritorio.ia.client import OllamaClient
from escritorio.orquestrador.orchestrator import OfficeOrchestrator

HTML_OFERTA = """
<html>
<head><title>Oferta NSI</title><meta property="product:price:amount" content="197"></head>
<body><p>R$ 197</p><p>Garantia de 7 dias</p><a href="/checkout">Finalizar compra</a></body>
</html>
"""


@pytest.fixture()
def orquestrador_offline(repository, temp_settings, monkeypatch):
    """Orquestrador com o LLM desligado (o comando NSI não precisa dele)."""

    async def fake_list_models(self):
        return []

    async def fake_chat(self, model, messages, **kwargs):
        raise AssertionError("chat não deve ser chamado no comando NSI")

    monkeypatch.setattr(OllamaClient, "list_models", fake_list_models)
    monkeypatch.setattr(OllamaClient, "chat_json", fake_chat)

    events: queue.Queue = queue.Queue()
    orquestrador = OfficeOrchestrator(repository, temp_settings, events)
    assert orquestrador.start(timeout=5)
    try:
        yield orquestrador, events
    finally:
        orquestrador.stop()


def _esperar_eventos(events: queue.Queue, tipos: set[str], timeout: float = 20.0) -> list:
    """Coleta eventos até achar TODOS os tipos pedidos (ou o tempo acabar)."""

    coletados: list = []
    encontrados: set[str] = set()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not tipos <= encontrados:
        try:
            event = events.get_nowait()
        except queue.Empty:
            time.sleep(0.03)
            continue
        coletados.append(event)
        encontrados.add(event.type)
    return coletados


def test_comando_nsi_no_chat_gera_relatorio(orquestrador_offline, monkeypatch):
    orquestrador, events = orquestrador_offline

    # O fetcher é trocado por um transporte local: o teste não depende de rede.
    monkeypatch.setattr(
        "escritorio.ia.nsi_fetcher.FetcherSeguro._cliente",
        lambda self: httpx.Client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, text=HTML_OFERTA)
            ),
            timeout=5.0,
            follow_redirects=False,
            headers={"User-Agent": self.user_agent},
        ),
    )
    monkeypatch.setattr(
        "escritorio.ia.nsi_fetcher._resolver",
        lambda host: ["93.184.216.34"],
    )

    orquestrador.submit_chat("NSI https://oferta-nsi-fake.test/curso")
    coletados = _esperar_eventos(events, {"nsi_relatorio"})

    tipos = [evento.type for evento in coletados]
    assert "nsi_iniciado" in tipos
    assert "nsi_progresso" in tipos
    assert "nsi_relatorio" in tipos

    relatorio = next(evento for evento in coletados if evento.type == "nsi_relatorio")
    caminho_md = Path(relatorio.data["caminho_md"])
    caminho_json = Path(relatorio.data["caminho_json"])
    assert caminho_md.exists()
    assert caminho_json.exists()
    assert caminho_md.parent.name == "ofertas"
    assert caminho_md.parent.parent == orquestrador.settings.reports_dir


def test_nsi_emite_progresso_por_etapa(orquestrador_offline, monkeypatch):
    orquestrador, events = orquestrador_offline

    monkeypatch.setattr(
        "escritorio.ia.nsi_fetcher.FetcherSeguro._cliente",
        lambda self: httpx.Client(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, text=HTML_OFERTA)
            ),
            timeout=5.0,
            follow_redirects=False,
            headers={"User-Agent": self.user_agent},
        ),
    )
    monkeypatch.setattr(
        "escritorio.ia.nsi_fetcher._resolver",
        lambda host: ["93.184.216.34"],
    )

    orquestrador.submit_chat("NSI 1 https://oferta-nsi-fake.test/curso")
    coletados = _esperar_eventos(events, {"nsi_relatorio"})

    progressos = [evento for evento in coletados if evento.type == "nsi_progresso"]
    assert progressos
    etapas = {evento.data["etapa"] for evento in progressos}
    assert "COLETOR" in etapas
    for evento in progressos:
        assert evento.data["status"] in ("pendente", "rodando", "ok", "erro", "cancelado")
        assert "mensagem" in evento.data
        assert "resultado" in evento.data


def test_nsi_com_url_interna_devolve_erro_como_dado(orquestrador_offline):
    orquestrador, events = orquestrador_offline

    orquestrador.submit_chat("NSI http://127.0.0.1:8080/")
    coletados = _esperar_eventos(events, {"nsi_relatorio", "chat_reply"})

    relatorio = next(
        (evento for evento in coletados if evento.type == "nsi_relatorio"), None
    )
    assert relatorio is not None
    assert relatorio.data["ok"] is False
    assert relatorio.data["erros"]

    resposta = next(
        (evento for evento in coletados if evento.type == "chat_reply"), None
    )
    assert resposta is not None
    assert "erro" in resposta.data["text"].lower()


def test_nsi_sem_url_mostra_uso(orquestrador_offline):
    orquestrador, events = orquestrador_offline

    orquestrador.submit_chat("NSI")
    coletados = _esperar_eventos(events, {"chat_reply"})

    resposta = next(evento for evento in coletados if evento.type == "chat_reply")
    assert resposta.data["action"] == "NSI_USO"
    assert "Uso:" in resposta.data["text"]
