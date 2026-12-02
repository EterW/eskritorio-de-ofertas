"""Serviço de agentes: snapshot do escritório, pausar/retomar e chat com o Diretor.

Fala com o ``OfficeOrchestrator`` (thread própria com asyncio) e consome a
fila de ``OfficeEvent`` a cada frame. A interface lê o estado pronto daqui.
"""

from __future__ import annotations

import logging
import queue
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from ..orquestrador.agents import AGENT_DEFINITIONS
from ..orquestrador.events import OfficeEvent

logger = logging.getLogger(__name__)

INTERVALO_SNAPSHOT_S = 2.0
MAX_MENSAGENS = 60


class Orquestrador(Protocol):
    def start(self, timeout: float = 8.0) -> bool: ...
    def stop(self) -> None: ...
    def request_snapshot(self) -> None: ...
    def toggle_agent(self, agent_id: str) -> None: ...
    def submit_chat(self, text: str) -> None: ...


@dataclass(slots=True)
class MensagemChat:
    autor: str  # "voce" | "diretor" | "sistema"
    texto: str


@dataclass(slots=True)
class AvisoAgentes:
    texto: str
    tom: str = "info"


@dataclass(slots=True)
class EstadoAgentes:
    snapshot: dict[str, Any] = field(default_factory=lambda: {"agents": [], "counters": {}, "state": "IA DESLIGADA"})
    mensagens: list[MensagemChat] = field(default_factory=list)
    pensando: bool = False
    conectado: bool = False


class ServicoAgentes:
    def __init__(self, orquestrador: Orquestrador | None, fila: queue.Queue[OfficeEvent] | None,
                 vida: Any | None = None) -> None:
        self.orquestrador = orquestrador
        self.fila = fila
        self.vida = vida
        self.estado = EstadoAgentes()
        self._ultimo_snapshot = 0.0
        self.avisos: list[AvisoAgentes] = []
        self.destaques: dict[str, str] = {}
        if not self.estado.snapshot["agents"]:
            self.estado.snapshot["agents"] = [
                {**definicao, "status": "PARADO", "paused": False, "current_task": ""} for definicao in AGENT_DEFINITIONS
            ]

    # ------------------------------------------------------------ ciclo

    def iniciar(self) -> None:
        if self.orquestrador is None:
            return
        self.estado.conectado = bool(self.orquestrador.start())
        self.orquestrador.request_snapshot()

    def parar(self) -> None:
        if self.orquestrador is not None:
            self.orquestrador.stop()

    def tique(self, agora: float | None = None) -> None:
        agora = time.monotonic() if agora is None else agora
        if self.orquestrador is not None and agora - self._ultimo_snapshot >= INTERVALO_SNAPSHOT_S:
            self._ultimo_snapshot = agora
            self.orquestrador.request_snapshot()
        self.consumir()

    def animar(self, dt: float, agora: float | None = None) -> None:
        """Avança a vida da cena (bonecos andando, balões) com o snapshot atual."""
        if self.vida is None:
            return
        self.vida.sincronizar(self.agentes())
        self.vida.atualizar(dt, agora)

    def consumir(self) -> None:
        if self.fila is None:
            return
        while True:
            try:
                evento = self.fila.get_nowait()
            except queue.Empty:
                return
            self._tratar(evento)

    def _tratar(self, evento: OfficeEvent) -> None:
        tipo, dados = evento.type, evento.data or {}
        if tipo == "snapshot":
            self.estado.snapshot = dados
        elif tipo == "agent_update":
            self._atualizar_agente(dados)
        elif tipo == "chat_pending":
            self.estado.pensando = True
        elif tipo == "chat_reply":
            self.estado.pensando = False
            self._mensagem("diretor", str(dados.get("text", "")))
        elif tipo == "chat_error":
            self.estado.pensando = False
            self._mensagem("sistema", f"Erro local: {dados.get('text', '')}")
        elif tipo in ("aviso", "ia_aviso", "ia_troca", "rh"):
            self.avisos.append(AvisoAgentes(str(dados.get("texto", "")), str(dados.get("tom", "info"))))
        elif tipo in ("report_ready", "plan_ready", "message_flush", "message_queued"):
            self.avisos.append(AvisoAgentes(str(dados.get("message", "Pronto.")), "sucesso"))
        elif tipo == "conversa" and self.vida is not None:
            falas = [(f.get("quem", ""), f.get("texto", "")) for f in dados.get("falas", [])]
            self.vida.iniciar_conversa(dados.get("a", ""), dados.get("b", ""), falas,
                                       resumo=dados.get("resumo", ""), tom=str(dados.get("tom", "normal")))
        elif tipo == "entrega" and self.vida is not None:
            self.vida.entrega(dados.get("de", ""), dados.get("para", ""), dados.get("texto", ""))

    def _atualizar_agente(self, dados: dict[str, Any]) -> None:
        for agente in self.estado.snapshot.get("agents", []):
            if agente.get("id") == dados.get("id"):
                agente.update(dados)
                return

    def _mensagem(self, autor: str, texto: str) -> None:
        if not texto:
            return
        self.estado.mensagens.append(MensagemChat(autor, texto))
        del self.estado.mensagens[:-MAX_MENSAGENS]

    def tirar_avisos(self) -> list[AvisoAgentes]:
        avisos, self.avisos = self.avisos, []
        return avisos

    # ------------------------------------------------------------ consultas e ações

    def definir_destaques(self, destaques: dict[str, str]) -> None:
        """Agentes que trabalham numa análise da interface: aparecem TRABALHANDO com a tarefa dada."""
        self.destaques = dict(destaques)

    def agentes(self) -> list[dict[str, Any]]:
        agentes = self.estado.snapshot.get("agents", [])
        if not self.destaques:
            return list(agentes)
        return [{**a, "status": "TRABALHANDO", "current_task": self.destaques[a.get("id", "")]}
                if a.get("id") in self.destaques and not a.get("paused") else a for a in agentes]

    def snapshot_visivel(self) -> dict[str, Any]:
        """Snapshot para desenhar a cena, já com os destaques aplicados."""
        return {**self.estado.snapshot, "agents": self.agentes()}

    def agente(self, agent_id: str | None) -> dict[str, Any] | None:
        return next((a for a in self.agentes() if a.get("id") == agent_id), None)

    def trabalhando(self) -> int:
        return sum(1 for a in self.agentes() if a.get("status") == "TRABALHANDO" and not a.get("paused"))

    def pausar_retomar(self, agent_id: str) -> None:
        agente = self.agente(agent_id)
        if agente is None:
            raise KeyError(f"Agente desconhecido: {agent_id}")
        if self.orquestrador is not None:
            self.orquestrador.toggle_agent(agent_id)
        agente["paused"] = not agente.get("paused", False)

    def enviar_chat(self, texto: str) -> bool:
        texto = texto.strip()
        if not texto:
            return False
        self._mensagem("voce", texto)
        if self.orquestrador is None:
            self._mensagem("sistema", "Orquestrador desligado nesta execução.")
            return True
        self.estado.pensando = True
        self.orquestrador.submit_chat(texto)
        return True
