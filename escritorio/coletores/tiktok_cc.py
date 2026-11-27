"""Coletor TikTok Creative Center (endpoint interno JSON).

AVISO: Este coletor usa endpoints NÃO OFICIAIS que podem mudar a qualquer momento.
Deve ser controlado pela flag `coletores_publicos_habilitados` no settings.json.
Quando desligado, o coletor nem é instanciado.
"""

from __future__ import annotations

import hashlib
import logging

from .base import (
    CollectorBase,
    CollectorFormatError,
    CollectorResult,
    estimate_ticket_from_text,
    guess_category,
)

logger = logging.getLogger(__name__)

# Endpoint interno que a UI do TikTok Creative Center chama (pode mudar)
TIKTOK_API = "https://ads.tiktok.com/business/creativecenter/api/v1/popular/trend/list"
TIKTOK_DETAIL_API = "https://ads.tiktok.com/business/creativecenter/api/v1/popular/trend/detail"

HEADERS = {
    "User-Agent": "EscritorioDeOfertas/1.0 (+uso local)",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://ads.tiktok.com/business/creativecenter/inspiration/popular/pc/en",
    "Origin": "https://ads.tiktok.com",
}


class TikTokCreativeCenterCollector(CollectorBase):
    """Coleta anúncios virais do TikTok Creative Center (FONTE NÃO OFICIAL)."""

    def __init__(
        self,
        region: str = "BR",
        period: str = "7",
        category: str = "all",
        count: int = 50,
    ) -> None:
        super().__init__("tiktok", rate_limit_seconds=3.0)
        self.region = region
        self.period = period
        self.category = category
        self.count = count

    async def collect(self) -> CollectorResult:
        params = {
            "region": self.region,
            "period": self.period,
            "category": self.category,
            "count": self.count,
        }

        try:
            data = await self._get_json(TIKTOK_API, params=params, headers=HEADERS)
            items = data.get("data", {}).get("list", [])
            logger.info(f"TikTok CC: {len(items)} itens recebidos")

            result = CollectorResult()
            result.raw_count = len(items)

            # Agrupar por áudio/estrutura para detectar trends
            audio_groups: dict[str, list[dict]] = {}
            for item in items:
                audio_id = item.get("music_id", "") or item.get("audio_id", "") or "sem_audio"
                audio_groups.setdefault(audio_id, []).append(item)

            for item in items:
                advertiser = item.get("advertiser_name", "Desconhecido")
                # ID estável: usar video_id/ad_id se disponível, senão hash do conteúdo
                creative_id = (
                    item.get("video_id", "")
                    or item.get("ad_id", "")
                    or self._make_content_hash(item, advertiser)
                )
                hook = item.get("video_title", "") or item.get("ad_text", "")
                cta = item.get("call_to_action", "") or item.get("button_text", "")
                lp_url = item.get("landing_page_url", "") or item.get("display_url", "")
                ad_url = f"https://www.tiktok.com/@{advertiser}/video/{creative_id}" if advertiser != "Desconhecido" else ""

                niche = self._guess_niche(f"{hook} {cta}")

                # Sinal de escala: mesmo áudio em múltiplos perfis
                audio_id = item.get("music_id", "") or item.get("audio_id", "")
                same_audio_count = len(audio_groups.get(audio_id, [])) if audio_id else 1
                scale_signal = f"{same_audio_count} vídeos com mesmo áudio" if same_audio_count > 1 else "Vídeo único"

                collected_ad = self._create_ad(
                    advertiser=advertiser,
                    creative_id=creative_id,
                    niche=niche,
                    hook=hook[:500],
                    cta=cta[:200],
                    scale_signal=scale_signal,
                    lp_url=lp_url,
                    ad_url=ad_url,
                    raw_payload=item,
                )
                result.ads.append(collected_ad)

            # Sinais de nicho por agrupamento de áudio
            for audio_id, group in audio_groups.items():
                if len(group) >= 3:
                    sample = group[0]
                    niche = self._guess_niche(sample.get("video_title", "") + " " + sample.get("ad_text", ""))
                    avg_ticket = sum(self._estimate_ticket_from_item(i) for i in group) / len(group)

                    signal = self._create_niche_signal(
                        niche=niche,
                        category=self._guess_category(niche),
                        heat_score=min(100.0, len(group) * 12.0),
                        ad_count=len(group),
                        sources=["tiktok"],
                        advertisers=list(set(i.get("advertiser_name", "") for i in group if i.get("advertiser_name"))),
                        avg_ticket=avg_ticket,
                        formats=["UGC/POV", "Spark Ads", "Stitch"],
                        hooks=[i.get("video_title", "")[:100] for i in group[:5]],
                        ctas=[i.get("call_to_action", "")[:100] for i in group[:5]],
                    )
                    result.niche_signals.append(signal)

            # Trending topics do TikTok (hashtags/categorias)
            for item in items[:20]:
                category_name = item.get("category_name", "")
                if category_name:
                    topic = self._create_trending_topic(
                        term=category_name,
                        category="tiktok_category",
                        growth_pct=float(item.get("popularity_score", 0)) * 10,
                        search_volume=item.get("view_count", 0),
                        related_terms=[item.get("video_title", "")[:50]],
                    )
                    result.trending_topics.append(topic)

            return result

        except CollectorFormatError as exc:
            logger.warning("TikTok CC format error: %s | body: %s", exc, exc.body_preview)
            return self._error_result(f"Erro de formato: {exc}")
        except Exception as exc:
            logger.exception("Erro inesperado TikTok CC")
            return self._error_result(f"Erro: {exc}")

    def _make_content_hash(self, item: dict, advertiser: str) -> str:
        """Gera ID determinístico baseado no conteúdo quando não há ID estável."""
        content = f"{advertiser}|{item.get('video_title', '')}|{item.get('ad_text', '')}|{item.get('landing_page_url', '')}"
        return hashlib.sha256(content.encode()).hexdigest()[:16]

    def _guess_niche(self, text: str) -> str:
        text_lower = text.lower()
        niche_keywords = {
            "Inglês": ["inglês", "ingles", "english", "fluência", "fluencia", "aprender inglês"],
            "Espanhol": ["espanhol", "spanish"],
            "Emagrecimento": ["emagrecer", "perder peso", "barriga", "dieta", "jejum", "treino", "fitness"],
            "Finanças": ["investir", "ações", "acoes", "fii", "renda fixa", "bolsa", "dividendos", "cartão", "cartao", "milhas"],
            "Renda Extra": ["renda extra", "ganhar dinheiro", "trabalhar em casa", "home office", "freelancer", "afiliado"],
            "Afiliado/Marketing Digital": ["afiliado", "hotmart", "monetizze", "eduzz", "kiwify", "tráfego", "trafego", "copy", "funil", "vsl"],
            "Tráfego Pago": ["tráfego pago", "trafego pago", "facebook ads", "google ads", "tiktok ads", "gestor"],
            "Dropshipping/E-commerce": ["dropshipping", "shopify", "ecommerce", "e-commerce", "loja virtual", "produto vencedor"],
            "Inteligência Artificial": ["ia", "inteligência artificial", "chatgpt", "prompt", "midjourney", "automação", "automacao", "agentes"],
            "Automação/No-Code": ["n8n", "make", "zapier", "no-code", "nocode", "workflow", "automatizar"],
            "PLR/MRR": ["plr", "mrr", "direitos de revenda", "revenda", "pacote pronto"],
            "Design/Canva": ["canva", "design", "criar posts", "social media", "identidade visual", "posts prontos"],
            "Produtividade/Notion": ["notion", "produtividade", "organização", "organizacao", "segundo cérebro", "second brain"],
            "Saúde/Estética": ["pele", "cabelo", "rugas", "colágeno", "colageno", "skincare", "anti-idade", "antiidade", "beleza"],
            "Relacionamento": ["conquista", "namoro", "relacionamento", "sedução", "seducao", "reconquistar", "ex"],
            "Concursos/Público": ["concurso", "público", "publico", "estudar", "aprovação", "aprovacao"],
        }
        for niche, keywords in niche_keywords.items():
            if any(kw in text_lower for kw in keywords):
                return niche
        return "Geral"

    def _guess_category(self, niche: str) -> str:
        return guess_category(niche)

    def _estimate_ticket_from_item(self, item: dict) -> float:
        text = f"{item.get('video_title', '')} {item.get('ad_text', '')} {item.get('call_to_action', '')}"
        return estimate_ticket_from_text(text)
