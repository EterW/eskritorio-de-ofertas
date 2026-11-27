"""Minerador Real — coleta ofertas/anúncios quentes de fontes reais."""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from escritorio.coletores import (
    MetaAdsCollector,
    TikTokCreativeCenterCollector,
    HotmartCollector,
)
from escritorio.coletores.base import CollectorResult
from escritorio.dados.repository import Repository

from .base import AgenteRealBase

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class MineradorRuntime:
    """Estado de execução do Minerador Real."""
    agent_id: str = "minerador"
    status: str = "PARADO"
    current_task: str = "Aguardando início"
    last_action: str = "Inicializado"
    paused: bool = False
    cycle_count: int = 0
    last_collector_run: dict[str, datetime] = field(default_factory=dict)
    _wake_event: asyncio.Event = field(default_factory=asyncio.Event)


class MineradorReal(AgenteRealBase):
    """Substitui o Minerador simulado por coleta real de anúncios/produtos."""

    def __init__(
        self,
        repository: Repository,
        emit_callback,
        settings: Any,
        rng: random.Random | None = None,
    ) -> None:
        super().__init__(repository, emit_callback, settings, rng)
        self.runtime = MineradorRuntime()

        # Configurar coletores com chaves do settings
        self.collectors = self._init_collectors()

    def _init_collectors(self) -> dict[str, Any]:
        """Inicializa coletores com credenciais do settings."""
        collectors = {}

        # Meta Ads Library
        meta_token = getattr(self.settings, "meta_access_token", None)
        graph_version = getattr(self.settings, "meta_graph_version", "v20.0")
        if meta_token:
            collectors["meta"] = MetaAdsCollector(
                access_token=meta_token,
                country="BR",
                days_back=7,
                limit=500,
                graph_version=graph_version,
            )
            logger.info("Meta Ads Collector configurado (Graph API %s)", graph_version)
        else:
            logger.info("Meta Ads: ausente (sem META_ACCESS_TOKEN)")

        # TikTok Creative Center (controlado por flag)
        if getattr(self.settings, "coletores_publicos_habilitados", False):
            collectors["tiktok"] = TikTokCreativeCenterCollector(
                region="BR",
                period="7",
                category="all",
                count=50,
            )
            logger.info("TikTok Creative Center Collector configurado (fonte não-oficial)")
        else:
            logger.info("TikTok Creative Center: Desativado (fonte não-oficial)")

        # Hotmart
        hotmart_client_id = getattr(self.settings, "hotmart_client_id", None)
        hotmart_client_secret = getattr(self.settings, "hotmart_client_secret", None)
        use_public = getattr(self.settings, "coletores_publicos_habilitados", False)
        collectors["hotmart"] = HotmartCollector(
            client_id=hotmart_client_id,
            client_secret=hotmart_client_secret,
            use_public=use_public,
            max_pages=3,
        )
        if hotmart_client_id and hotmart_client_secret:
            logger.info("Hotmart Collector configurado (API oficial + público=%s)", use_public)
        else:
            logger.info("Hotmart Collector: apenas API oficial (sem credenciais)")

        return collectors

    texto_inicio = "Iniciando coletores..."
    texto_proximo = "Próxima coleta em {minutos} min"

    def _intervalo_minutos(self) -> float:
        min_min = getattr(self.settings, "coleta_intervalo_min", 30)
        max_min = getattr(self.settings, "coleta_intervalo_max", 60)
        return self.rng.uniform(min_min, max_min)

    async def _ciclo(self) -> None:
        await self._collect_all_sources()

    async def shutdown(self) -> None:
        """Fecha clientes HTTP de todos os coletores."""
        for collector in self.collectors.values():
            if hasattr(collector, 'aclose'):
                await collector.aclose()

    async def _collect_all_sources(self) -> None:
        """Executa todos os coletores em paralelo."""
        self.runtime.cycle_count += 1
        self._update_status("TRABALHANDO", f"Ciclo #{self.runtime.cycle_count} - Coletando dados...")

        tasks = []
        for name, collector in self.collectors.items():
            tasks.append(self._run_collector(name, collector))

        results: list[CollectorResult] = await asyncio.gather(*tasks, return_exceptions=True)

        total_ads = 0
        total_signals = 0
        all_errors = []

        for i, result in enumerate(results):
            collector_name = list(self.collectors.keys())[i]
            if isinstance(result, Exception):
                logger.exception(f"Erro no coletor {collector_name}")
                all_errors.append(f"{collector_name}: {result}")
                continue

            if not isinstance(result, CollectorResult):
                continue

            self.runtime.last_collector_run[collector_name] = datetime.now(timezone.utc)

            for ad in result.ads:
                self.repository.upsert_collected_ad(ad)
                total_ads += 1

            for signal in result.niche_signals:
                self.repository.upsert_niche_signal(signal)
                total_signals += 1

            all_errors.extend(result.errors)

        if total_ads > 0:
            self._update_status(
                "TRABALHANDO",
                f"Ciclo #{self.runtime.cycle_count} OK: {total_ads} anúncios, {total_signals} sinais",
            )
        else:
            self._update_status("ERRO", f"Ciclo #{self.runtime.cycle_count}: 0 anúncios coletados")

        if all_errors:
            error_msg = "; ".join(all_errors[:3])
            self._update_status("ERRO", f"Erros: {error_msg}")
            logger.warning(f"Minerador erros: {all_errors}")

    async def _run_collector(self, name: str, collector: Any) -> CollectorResult:
        """Executa um coletor individual com timeout."""
        try:
            self._update_status("TRABALHANDO", f"Coletando {name}...")
            return await asyncio.wait_for(collector.collect(), timeout=60.0)
        except asyncio.TimeoutError:
            logger.warning(f"Timeout no coletor {name}")
            result = CollectorResult()
            result.errors.append(f"{name}: timeout 60s")
            return result
        except Exception as exc:
            logger.exception(f"Erro no coletor {name}")
            result = CollectorResult()
            result.errors.append(f"{name}: {exc}")
            return result

    def get_status(self) -> dict[str, Any]:
        return {
            **self._status_base(),
            "last_collector_run": {
                k: v.isoformat() for k, v in self.runtime.last_collector_run.items()
            },
            "collectors_configured": list(self.collectors.keys()),
        }
