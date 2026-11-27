from __future__ import annotations

import queue
import time

from escritorio.ia.client import OllamaClient
from escritorio.orquestrador.orchestrator import OfficeOrchestrator


def test_orchestrator_starts_simulated_agents_offline(repository, temp_settings, monkeypatch):
    async def fake_list_models(self):
        return []

    async def fake_chat(self, model, messages, **kwargs):
        raise AssertionError("chat não deve ser chamado neste teste")

    monkeypatch.setattr(OllamaClient, "list_models", fake_list_models)
    monkeypatch.setattr(OllamaClient, "chat_json", fake_chat)
    events: queue.Queue = queue.Queue()
    orchestrator = OfficeOrchestrator(repository, temp_settings, events)
    assert orchestrator.start(timeout=5)
    try:
        deadline = time.monotonic() + 3
        snapshot = None
        while time.monotonic() < deadline:
            try:
                event = events.get_nowait()
            except queue.Empty:
                time.sleep(0.03)
                continue
            if event.type == "snapshot":
                snapshot = event.data
                break
        assert snapshot is not None
        # agentes_reais_habilitados=False (fixture): todos os 13 agentes simulados
        # (minerador, tendencias e analista_metricas voltam à simulação)
        ids = [a["id"] for a in snapshot["agents"]]
        assert len(ids) == 13
        assert len(set(ids)) == len(ids), "agente duplicado no snapshot"
        assert "analista_metricas" in ids
        assert snapshot["state"] == "IA DESLIGADA"
    finally:
        orchestrator.stop()
