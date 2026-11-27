"""Base comum dos agentes reais (Minerador, Tendências, Analista de Métricas).

Antes, os três agentes tinham cópias idênticas de: loop com pausa
interrompível, ``stop``, ``toggle_pause`` e ``_update_status``. Este módulo
concentra esse comportamento num só lugar.
"""

from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Callable
from typing import Any

from escritorio.dados.repository import Repository

logger = logging.getLogger(__name__)

STATUS_TRABALHANDO = "TRABALHANDO"
STATUS_PARADO = "PARADO"


class AgenteRealBase:
    """Ciclo de vida compartilhado. Subclasses definem ``runtime``,
    ``_ciclo()``, ``_intervalo_minutos()`` e os textos de status."""

    runtime: Any  # dataclass com agent_id, status, current_task, last_action, paused, _wake_event

    texto_inicio = "Iniciando..."
    texto_proximo = "Próximo ciclo em {minutos} min"

    def __init__(
        self,
        repository: Repository,
        emit_callback: Callable[[dict[str, Any]], None],
        settings: Any,
        rng: random.Random | None = None,
    ) -> None:
        self.repository = repository
        self.emit = emit_callback
        self.settings = settings
        self.rng = rng or random.Random(20261124)
        self._running = False

    # ===== Pontos de extensão =====

    async def _ciclo(self) -> None:  # pragma: no cover - abstrato
        raise NotImplementedError

    def _intervalo_minutos(self) -> float:  # pragma: no cover - abstrato
        raise NotImplementedError

    # ===== Loop =====

    async def run(self) -> None:
        self._running = True
        self._update_status(STATUS_TRABALHANDO, self.texto_inicio)
        await self._ciclo()

        while self._running:
            if self.runtime.paused:
                self._update_status(STATUS_PARADO, "Pausado pelo Diretor")
                await self._dormir(5.0)
                continue

            minutos = self._intervalo_minutos()
            self._update_status(STATUS_TRABALHANDO, self.texto_proximo.format(minutos=int(minutos)))
            await self._dormir(minutos * 60)

            if not self.runtime.paused and self._running:
                await self._ciclo()

    async def _dormir(self, segundos: float) -> None:
        """Espera interrompível: ``stop`` e ``toggle_pause`` acordam na hora."""
        self.runtime._wake_event.clear()
        try:
            await asyncio.wait_for(self.runtime._wake_event.wait(), timeout=segundos)
        except TimeoutError:
            pass

    def stop(self) -> None:
        self._running = False
        self.runtime._wake_event.set()

    # ===== Estado =====

    def _update_status(self, status: str, action: str) -> None:
        self.runtime.status = status
        self.runtime.current_task = action
        self.runtime.last_action = action
        self.repository.update_agent(
            self.runtime.agent_id,
            status=status,
            current_task=action,
            last_action=action,
            paused=self.runtime.paused,
        )
        self.emit(
            {
                "agent_id": self.runtime.agent_id,
                "status": status,
                "current_task": action,
                "last_action": action,
                "paused": self.runtime.paused,
            }
        )

    def toggle_pause(self) -> bool:
        self.runtime.paused = not self.runtime.paused
        status = STATUS_PARADO if self.runtime.paused else STATUS_TRABALHANDO
        action = "Pausado pelo Diretor" if self.runtime.paused else "Retomado pelo Diretor"
        self._update_status(status, action)
        self.runtime._wake_event.set()
        self.repository.add_agent_log(self.runtime.agent_id, action)
        return self.runtime.paused

    def _status_base(self) -> dict[str, Any]:
        return {
            "agent_id": self.runtime.agent_id,
            "status": self.runtime.status,
            "current_task": self.runtime.current_task,
            "last_action": self.runtime.last_action,
            "paused": self.runtime.paused,
            "cycle_count": self.runtime.cycle_count,
        }
