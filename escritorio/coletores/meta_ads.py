"""Coletor Meta Ads Library via Graph API (oficial).

NOTA: A API ads_archive da Graph API exige verificação de identidade e,
para anúncios COMERCIAIS, só cobre anúncios veiculados na UE/Reino Unido.
Fora disso (incluindo Brasil), cobre apenas anúncios políticos/sociais.
Para o Brasil, provavelmente retornará vazio para anúncios comerciais.

Doc: https://developers.facebook.com/docs/marketing-api/reference/ads-archive
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone

from .base import (
    CollectorBase,
    CollectorFormatError,
    CollectorResult,
    detect_format,
    estimate_ticket_from_text,
    guess_category,
)

logger = logging.getLogger(__name__)

DEFAULT_FIELDS = (
    "id,ad_creative_body,ad_creative_link_title,ad_creative_link_description,"
    "ad_snapshot_url,page_name,page_id,currency,delivery_by_region,"
    "demographic_distribution,estimated_audience_size,publisher_platforms,"
    "impressions,ad_creation_time"
)


class MetaAdsCollector(CollectorBase):
    """Coleta anúncios ativos via Meta Graph API (ads_archive)."""

    def __init__(
        self,
        access_token: str | None = None,
        country: str = "BR",
        days_back: int = 7,
        limit: int = 500,
        graph_version: str = "v27.0",
    ) -> None:
        super().__init__("meta", rate_limit_seconds=2.0)  # Meta: ~200 req/h
        self.access_token = access_token or os.getenv("META_ACCESS_TOKEN")
        self.country = country
        self.days_back = days_back
        self.limit = limit
        self.graph_version = graph_version
        self.graph_url = f"https://graph.facebook.com/{graph_version}/ads_archive"

    async def collect(self) -> CollectorResult:
        if not self.access_token:
            return self._error_result("META_ACCESS_TOKEN não configurado")

        # A API espera data no formato AAAA-MM-DD (não epoch).
        since = (datetime.now(timezone.utc) - timedelta(days=self.days_back)).strftime("%Y-%m-%d")

        params = {
            "access_token": self.access_token,
            "ad_reached_countries": f"['{self.country}']",
            "ad_active_status": "ACTIVE",
            "ad_delivery_date_min": since,
            "fields": DEFAULT_FIELDS,
            "limit": self.limit,
        }

        try:
            data = await self._get_json(self.graph_url, params=params)
            ads_data = data.get("data", [])
            logger.info(f"Meta Ads: {len(ads_data)} anúncios brutos recebidos")

            result = CollectorResult()
            result.raw_count = len(ads_data)

            # Agrupar por anunciante para detectar escala
            advertiser_groups: dict[str, list[dict]] = {}
            for ad in ads_data:
                page_name = ad.get("page_name", "Desconhecido")
                advertiser_groups.setdefault(page_name, []).append(ad)

            for advertiser, ads in advertiser_groups.items():
                ads_count = len(ads)
                scale_signal = f"{ads_count} anúncios ativos (últimos {self.days_back}d)"

                for ad in ads:
                    creative_id = ad.get("id", "")
                    hook = ad.get("ad_creative_body", "") or ad.get("ad_creative_link_description", "")
                    cta = ad.get("ad_creative_link_title", "")
                    lp_url = ad.get("ad_snapshot_url", "")
                    ad_url = f"https://www.facebook.com/ads/library/?id={creative_id}"

                    niche = self._guess_niche(f"{hook} {cta}")

                    collected_ad = self._create_ad(
                        advertiser=advertiser,
                        creative_id=creative_id,
                        niche=niche,
                        hook=hook[:500],
                        cta=cta[:200],
                        scale_signal=scale_signal,
                        lp_url=lp_url,
                        ad_url=ad_url,
                        raw_payload=ad,
                    )
                    result.ads.append(collected_ad)

                # Sinal de nicho por anunciante (se tiver muitos ads)
                if ads_count >= 3:
                    niche = self._guess_niche(" ".join(
                        a.get("ad_creative_body", "") + " " + a.get("ad_creative_link_title", "")
                        for a in ads[:5]
                    ))
                    avg_ticket = sum(
                        self._estimate_ticket_from_ad(a) for a in ads
                    ) / len(ads)

                    signal = self._create_niche_signal(
                        niche=niche,
                        category=self._guess_category(niche),
                        heat_score=min(100.0, ads_count * 8.0),
                        ad_count=ads_count,
                        sources=["meta"],
                        advertisers=[advertiser],
                        avg_ticket=avg_ticket,
                        formats=list(set(self._detect_format(a.get("ad_creative_body", "")) for a in ads)),
                        hooks=[a.get("ad_creative_body", "")[:100] for a in ads[:5]],
                        ctas=[a.get("ad_creative_link_title", "")[:100] for a in ads[:5]],
                    )
                    result.niche_signals.append(signal)

            return result

        except CollectorFormatError as exc:
            logger.warning("Meta Ads recusou: %s", exc)
            return self._error_result(str(exc))
        except Exception as exc:
            logger.exception("Erro inesperado Meta Ads")
            return self._error_result(f"Erro: {exc}")

    def _guess_niche(self, text: str) -> str:
        text_lower = text.lower()
        niche_keywords = {
            "Inglês": ["inglês", "ingles", "english", "fluência", "fluencia", "falar inglês"],
            "Espanhol": ["espanhol", "spanish", "hablar español"],
            "Emagrecimento": ["emagrecer", "perder peso", "barriga", "dieta", "jejum", "low carb", "keto"],
            "Finanças": ["investir", "ações", "acoes", "fii", "renda fixa", "bolsa", "dividendos", "dinheiro"],
            "Renda Extra": ["renda extra", "ganhar dinheiro", "trabalhar em casa", "home office", "freelancer"],
            "Afiliado/Marketing Digital": ["afiliado", "hotmart", "monetizze", "eduzz", "tráfego", "trafego", "copy", "funil", "vsl"],
            "Tráfego Pago": ["tráfego pago", "trafego pago", "facebook ads", "google ads", "tiktok ads", "gestor de tráfego"],
            "Dropshipping/E-commerce": ["dropshipping", "shopify", "ecommerce", "e-commerce", "loja virtual", "produto vencedor"],
            "Inteligência Artificial": ["ia", "inteligência artificial", "chatgpt", "prompt", "midjourney", "automação", "automacao"],
            "Automação/No-Code": ["n8n", "make", "zapier", "no-code", "nocode", "automação", "automacao", "workflow"],
            "PLR/MRR": ["plr", "mrr", "direitos de revenda", "revenda", "pacote pronto", "entrega imediata"],
            "Design/Canva": ["canva", "design", "criar posts", "social media", "identidade visual"],
            "Produtividade/Notion": ["notion", "produtividade", "organização", "organizacao", "segundo cérebro", "second brain"],
            "Saúde/Estética": ["pele", "cabelo", "rugas", "colágeno", "colageno", "skincare", "anti-idade", "antiidade"],
            "Relacionamento": ["conquista", "namoro", "relacionamento", "sedução", "seducao", "reconquistar"],
            "Concursos/Público": ["concurso", "público", "publico", "estudar", "aprovação", "aprovacao"],
        }
        for niche, keywords in niche_keywords.items():
            if any(kw in text_lower for kw in keywords):
                return niche
        return "Geral"

    def _guess_category(self, niche: str) -> str:
        return guess_category(niche)

    def _estimate_ticket_from_ad(self, ad: dict) -> float:
        text = f"{ad.get('ad_creative_body', '')} {ad.get('ad_creative_link_title', '')}"
        return estimate_ticket_from_text(text)

    def _detect_format(self, text: str) -> str:
        return detect_format(text)
