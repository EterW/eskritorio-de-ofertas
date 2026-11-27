"""Tendências Real — analisa sinais de nicho e tendências de busca."""

from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from escritorio.coletores import GoogleTrendsCollector
from escritorio.coletores.base import CollectorResult
from escritorio.dados.models import NicheSignal
from escritorio.dados.repository import Repository

from escritorio.coletores.base import guess_category
from .base import AgenteRealBase

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class TendenciasRuntime:
    agent_id: str = "tendencias"
    status: str = "PARADO"
    current_task: str = "Aguardando início"
    last_action: str = "Inicializado"
    paused: bool = False
    cycle_count: int = 0
    last_analysis: datetime | None = None
    top_niches_cache: list[dict] = field(default_factory=list)
    _wake_event: asyncio.Event = field(default_factory=asyncio.Event)


class TendenciasReal(AgenteRealBase):
    """Analisa dados coletados + Google Trends para gerar sinais de nicho quente."""

    def __init__(
        self,
        repository: Repository,
        emit_callback,
        settings: Any,
        rng: random.Random | None = None,
    ) -> None:
        super().__init__(repository, emit_callback, settings, rng)
        self.runtime = TendenciasRuntime()

        # Google Trends collector (só SerpAPI)
        serpapi_key = getattr(self.settings, "serpapi_key", None)
        self.trends_collector = GoogleTrendsCollector(
            serpapi_key=serpapi_key,
            geo="BR",
        )
        logger.info(f"Google Trends Collector configurado (SerpAPI: {bool(serpapi_key)})")

    texto_inicio = "Iniciando análise de tendências..."
    texto_proximo = "Próxima análise em {minutos} min"

    def _intervalo_minutos(self) -> float:
        return self.rng.uniform(60, 120)

    async def _ciclo(self) -> None:
        await self._analyze_cycle()

    async def shutdown(self) -> None:
        """Fecha clientes HTTP."""
        if hasattr(self.trends_collector, 'aclose'):
            await self.trends_collector.aclose()

    async def _analyze_cycle(self) -> None:
        """Ciclo completo: coleta trends + agrega sinais do banco."""
        self.runtime.cycle_count += 1
        self._update_status("TRABALHANDO", f"Ciclo #{self.runtime.cycle_count} - Buscando Google Trends...")

        # 1. Coletar Google Trends
        trends_result = await self._safe_collect_trends()

        # 2. Persistir trending topics
        for topic in trends_result.trending_topics:
            self.repository.upsert_trending_topic(topic)

        # 3. Agregar sinais de nicho do banco (anúncios + trends)
        await self._aggregate_niche_signals()

        # 4. Atualizar cache de top nichos para o Diretor
        self.runtime.top_niches_cache = self._get_top_niches_for_director()

        self.runtime.last_analysis = datetime.now(timezone.utc)
        self._update_status(
            "TRABALHANDO",
            f"Ciclo #{self.runtime.cycle_count} OK: {len(trends_result.trending_topics)} trends, "
            f"{len(self.runtime.top_niches_cache)} nichos quentes",
        )

    async def _safe_collect_trends(self) -> CollectorResult:
        try:
            return await asyncio.wait_for(self.trends_collector.collect(), timeout=60.0)
        except asyncio.TimeoutError:
            logger.warning("Timeout Google Trends")
            result = CollectorResult()
            result.errors.append("Google Trends: timeout 60s")
            return result
        except Exception as exc:
            logger.exception("Erro Google Trends")
            result = CollectorResult()
            result.errors.append(f"Google Trends: {exc}")
            return result

    async def _aggregate_niche_signals(self) -> None:
        """Agrega sinais de nicho combinando anúncios coletados + trends."""
        unprocessed_ads = self.repository.list_unprocessed_ads(limit=1000)

        if not unprocessed_ads:
            logger.info("Nenhum anúncio novo para processar")
            return

        niche_data: dict[str, dict] = {}
        for ad in unprocessed_ads:
            niche = ad.niche or "Geral"
            if niche not in niche_data:
                niche_data[niche] = {
                    "ads": [],
                    "sources": set(),
                    "advertisers": set(),
                    "formats": set(),
                    "hooks": [],
                    "ctas": [],
                    "tickets": [],
                }
            data = niche_data[niche]
            data["ads"].append(ad)
            data["sources"].add(ad.source)
            if ad.advertiser:
                data["advertisers"].add(ad.advertiser)
            if ad.format:
                data["formats"].add(ad.format)
            if ad.hook:
                data["hooks"].append(ad.hook[:100])
            if ad.cta:
                data["ctas"].append(ad.cta[:100])
            if ad.ticket_estimate:
                data["tickets"].append(ad.ticket_estimate)

        trending = self.repository.list_trending_topics(commercial_only=True, limit=100)
        for topic in trending:
            niche = self._map_topic_to_niche(topic.term)
            if niche not in niche_data:
                niche_data[niche] = {
                    "ads": [],
                    "sources": set(),
                    "advertisers": set(),
                    "formats": set(),
                    "hooks": [],
                    "ctas": [],
                    "tickets": [],
                }
            data = niche_data[niche]
            data["sources"].add("google_trends")
            data["hooks"].append(topic.term)

        for niche, data in niche_data.items():
            if len(data["ads"]) == 0 and "google_trends" not in data["sources"]:
                continue

            ad_count = len(data["ads"])
            has_trends = "google_trends" in data["sources"]
            source_count = len(data["sources"])

            heat = min(100.0, ad_count * 2.0 + source_count * 10.0 + (30.0 if has_trends else 0))

            avg_ticket = sum(data["tickets"]) / len(data["tickets"]) if data["tickets"] else 0.0

            signal = NicheSignal(
                id=self._make_niche_id(niche),
                niche=niche,
                category=self._guess_category(niche),
                heat_score=heat,
                ad_count_7d=ad_count,
                top_sources=str(list(data["sources"])),
                top_advertisers=str(list(data["advertisers"])[:10]),
                avg_ticket_estimate=avg_ticket,
                common_formats=str(list(data["formats"])[:10]),
                common_hooks=str(data["hooks"][:10]),
                common_ctas=str(data["ctas"][:10]),
            )
            self.repository.upsert_niche_signal(signal)

        ad_ids = [ad.id for ad in unprocessed_ads]
        self.repository.mark_ads_processed(ad_ids)
        logger.info(f"Agregação: {len(niche_data)} nichos, {len(ad_ids)} anúncios processados")

    def _get_top_niches_for_director(self) -> list[dict]:
        signals = self.repository.get_top_niches(limit=10)
        return [
            {
                "niche": s.niche,
                "category": s.category,
                "heat": round(s.heat_score, 1),
                "ads_7d": s.ad_count_7d,
                "sources": s.top_sources,
                "avg_ticket": round(s.avg_ticket_estimate, 2),
                "top_format": s.common_formats[:50] if s.common_formats else "",
                "top_hook": s.common_hooks[:80] if s.common_hooks else "",
            }
            for s in signals
        ]

    def _make_niche_id(self, niche: str) -> str:
        import hashlib
        slug = niche.lower().strip().replace(" ", "-").replace("/", "-")
        return hashlib.sha256(slug.encode()).hexdigest()[:16]

    def _guess_category(self, niche: str) -> str:
        return guess_category(niche)

    def _map_topic_to_niche(self, term: str) -> str:
        term_lower = term.lower()
        mappings = {
            "inglês": "Inglês", "english": "Inglês", "fluência": "Inglês",
            "espanhol": "Espanhol",
            "emagrecer": "Emagrecimento", "perder peso": "Emagrecimento", "dieta": "Emagrecimento",
            "investir": "Finanças", "ações": "Finanças", "fii": "Finanças", "dividendos": "Finanças",
            "renda extra": "Renda Extra", "ganhar dinheiro": "Renda Extra",
            "afiliado": "Afiliado/Marketing Digital", "hotmart": "Afiliado/Marketing Digital",
            "tráfego pago": "Tráfego Pago", "facebook ads": "Tráfego Pago",
            "dropshipping": "Dropshipping/E-commerce", "shopify": "Dropshipping/E-commerce",
            "ia": "Inteligência Artificial", "chatgpt": "Inteligência Artificial", "prompt": "Inteligência Artificial",
            "n8n": "Automação/No-Code", "make": "Automação/No-Code", "automação": "Automação/No-Code",
            "plr": "PLR/MRR", "mrr": "PLR/MRR", "direitos de revenda": "PLR/MRR",
            "canva": "Design/Canva", "notion": "Produtividade/Notion",
            "pele": "Saúde/Estética", "skincare": "Saúde/Estética", "colágeno": "Saúde/Estética",
            "conquista": "Relacionamento", "namoro": "Relacionamento",
            "concurso": "Concursos/Público",
        }
        for kw, niche in mappings.items():
            if kw in term_lower:
                return niche
        return "Geral"

    def get_status(self) -> dict[str, Any]:
        return {
            **self._status_base(),
            "last_analysis": self.runtime.last_analysis.isoformat() if self.runtime.last_analysis else None,
            "top_niches_count": len(self.runtime.top_niches_cache),
        }
