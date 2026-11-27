"""Analista de Métricas Real — processa métricas importadas e gera diagnósticos."""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from escritorio.dados.repository import Repository
from escritorio.metricas.analista import gerar_resumo_analista

from .base import AgenteRealBase

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AnalistaMetricasRuntime:
    agent_id: str = "analista_metricas"
    status: str = "PARADO"
    current_task: str = "Aguardando início"
    last_action: str = "Inicializado"
    paused: bool = False
    cycle_count: int = 0
    last_analysis: datetime | None = None
    last_resumo: str = ""
    cpa_alvo: float = 50.0
    roas_alvo: float = 2.0
    _wake_event: asyncio.Event = field(default_factory=asyncio.Event)


class AnalistaMetricasReal(AgenteRealBase):
    """Analisa métricas importadas (AdMetric) e gera diagnósticos por regras determinísticas."""

    def __init__(
        self,
        repository: Repository,
        emit_callback,
        settings: Any,
        rng: random.Random | None = None,
    ) -> None:
        super().__init__(repository, emit_callback, settings, rng)
        self.runtime = AnalistaMetricasRuntime()

        # Limiares do settings (com defaults)
        self.cpa_alvo = getattr(settings, "cpa_alvo", 50.0)
        self.roas_alvo = getattr(settings, "roas_alvo", 2.0)

    texto_inicio = "Iniciando analista de métricas..."
    texto_proximo = "Próxima análise em {minutos} min"

    def _intervalo_minutos(self) -> float:
        return self.rng.uniform(30, 60)

    async def _ciclo(self) -> None:
        await self._analyze_cycle()

    async def _analyze_cycle(self) -> None:
        """Busca métricas recentes e gera resumo para o Diretor."""
        self.runtime.cycle_count += 1
        self._update_status("TRABALHANDO", f"Ciclo #{self.runtime.cycle_count} - Analisando métricas...")

        # Buscar métricas dos últimos 30 dias com gasto mínimo
        metrics = self.repository.get_ad_metrics_for_analysis(min_gasto=1.0, days=30)

        if not metrics:
            self._update_status("TRABALHANDO", "Nenhuma métrica com gasto > 0 para analisar")
            return

        # Gerar resumo
        resumo = gerar_resumo_analista(metrics, self.cpa_alvo, self.roas_alvo)
        self.runtime.last_resumo = resumo
        self.runtime.last_analysis = datetime.now(timezone.utc)

        self._update_status(
            "TRABALHANDO",
            f"Ciclo #{self.runtime.cycle_count} OK: {len(metrics)} anúncios analisados",
        )

    def get_status(self) -> dict[str, Any]:
        return {
            **self._status_base(),
            "last_analysis": self.runtime.last_analysis.isoformat() if self.runtime.last_analysis else None,
            "cpa_alvo": self.cpa_alvo,
            "roas_alvo": self.roas_alvo,
        }

    def get_resumo(self) -> str:
        return self.runtime.last_resumo
