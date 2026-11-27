"""Coletor Google Trends (via SerpAPI - oficial).

Google Trends direto (HTML/JSON interno) é instável e não-oficial.
Use SerpAPI quando houver serpapi_key configurada.
Sem chave, coletor fica desativado com mensagem clara.
"""

from __future__ import annotations

import logging
import os

from .base import CollectorBase, CollectorResult, CollectorFormatError

logger = logging.getLogger(__name__)

SERPAPI_URL = "https://serpapi.com/search.json"


class GoogleTrendsCollector(CollectorBase):
    """Coleta tendências diárias do Google Trends via SerpAPI."""

    def __init__(
        self,
        serpapi_key: str | None = None,
        geo: str = "BR",
    ) -> None:
        super().__init__("google_trends", rate_limit_seconds=2.0)
        self.serpapi_key = serpapi_key or os.getenv("SERPAPI_KEY")
        self.geo = geo

        if not self.serpapi_key:
            logger.warning("SerpAPI key não configurada - Google Trends Collector DESATIVADO")

    async def collect(self) -> CollectorResult:
        result = CollectorResult()

        if not self.serpapi_key:
            result.errors.append("SERPAPI_KEY não configurada - coletor desativado")
            return result

        try:
            return await self._collect_serpapi()

        except CollectorFormatError as exc:
            logger.warning("Google Trends format error: %s | body: %s", exc, exc.body_preview)
            result.errors.append(f"SerpAPI formato: {exc}")
            return result
        except Exception as exc:
            logger.exception("Erro Google Trends")
            result.errors.append(f"SerpAPI: {exc}")
            return result

    async def _collect_serpapi(self) -> CollectorResult:
        """Usa SerpAPI (confiável, 100 req/mês grátis)."""
        result = CollectorResult()

        params = {
            "engine": "google_trends",
            "api_key": self.serpapi_key,
            "geo": self.geo,
            "data_type": "daily_trends",
        }

        data = await self._get_json(SERPAPI_URL, params=params)
        trends = data.get("daily_trends", []) or data.get("trending_searches", [])
        logger.info(f"Google Trends (SerpAPI): {len(trends)} tendências")

        for trend in trends[:50]:
            term = trend.get("query", "") or trend.get("keyword", "")
            if not term:
                continue

            related = []
            if "related_queries" in trend:
                related = [r.get("query", "") for r in trend["related_queries"][:10]]

            topic = self._create_trending_topic(
                term=term,
                category="google_trends_daily",
                growth_pct=float(trend.get("traffic_increase_percentage", 0) or 0),
                search_volume=int(trend.get("search_volume", 0) or 0),
                related_terms=related,
            )
            result.trending_topics.append(topic)
            result.raw_count += 1

        return result


# Exploding Topics Collector (opcional - requer API key paga separada)
class ExplodingTopicsCollector(CollectorBase):
    """Coletor Exploding Topics (precisa API key paga)."""

    def __init__(self, api_key: str | None = None) -> None:
        super().__init__("exploding_topics", rate_limit_seconds=5.0)
        self.api_key = api_key or os.getenv("EXPLODING_TOPICS_KEY")

        if not self.api_key:
            logger.warning("EXPLODING_TOPICS_KEY não configurada - Exploding Topics Collector DESATIVADO")

    async def collect(self) -> CollectorResult:
        result = CollectorResult()

        if not self.api_key:
            result.errors.append("EXPLODING_TOPICS_KEY não configurado")
            return result

        try:
            headers = {"Authorization": f"Bearer {self.api_key}"}
            data = await self._get_json(
                "https://api.explodingtopics.com/v1/topics",
                headers=headers,
                params={"category": "all", "time_period": "3months", "limit": 50},
            )

            for topic_data in data.get("topics", []):
                term = topic_data.get("name", "")
                growth = float(topic_data.get("growth", 0))
                volume = int(topic_data.get("search_volume", 0))
                category = topic_data.get("category", "")
                related = topic_data.get("related_topics", [])

                topic = self._create_trending_topic(
                    term=term,
                    category=f"exploding_{category}",
                    growth_pct=growth,
                    search_volume=volume,
                    related_terms=related[:10],
                )
                result.trending_topics.append(topic)
                result.raw_count += 1

            logger.info(f"Exploding Topics: {result.raw_count} tópicos")
            return result

        except CollectorFormatError as exc:
            logger.warning("Exploding Topics format error: %s | body: %s", exc, exc.body_preview)
            result.errors.append(f"Exploding Topics formato: {exc}")
            return result
        except Exception as exc:
            logger.exception("Erro Exploding Topics")
            result.errors.append(f"Exploding Topics: {exc}")
            return result
