"""O vigia de progresso do NSI no orquestrador termina quando a análise termina (sem thread eterna)."""

from __future__ import annotations

import queue
import threading

from escritorio.orquestrador.nsi_pipeline import EventoProgresso
from escritorio.orquestrador.orchestrator import FIM_PROGRESSO, vigiar_progresso


def test_vigia_repassa_eventos_e_termina_no_marcador() -> None:
    fila: queue.Queue = queue.Queue()
    emitidos: list[tuple[str, dict]] = []
    vigia = threading.Thread(target=vigiar_progresso, args=(fila, lambda tipo, dados: emitidos.append((tipo, dados))))
    vigia.start()
    fila.put(EventoProgresso(etapa="COLETOR", status="rodando", mensagem="lendo"))
    fila.put(EventoProgresso(etapa="COLETOR", status="ok", mensagem="pronto"))
    fila.put(FIM_PROGRESSO)
    vigia.join(2)
    assert not vigia.is_alive()
    assert [d["status"] for _, d in emitidos] == ["rodando", "ok"]
    assert all(tipo == "nsi_progresso" for tipo, _ in emitidos)


def test_vigia_sobrevive_a_falha_ao_emitir() -> None:
    fila: queue.Queue = queue.Queue()

    def emitir(tipo: str, dados: dict) -> None:
        raise RuntimeError("fila da UI fechada")

    vigia = threading.Thread(target=vigiar_progresso, args=(fila, emitir))
    vigia.start()
    fila.put(EventoProgresso(etapa="COLETOR", status="ok"))
    fila.put(FIM_PROGRESSO)
    vigia.join(2)
    assert not vigia.is_alive()
