"""Classe base e contrato para coletores."""

from __future__ import annotations

import hashlib
import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import httpx

from escritorio.config.logging_config import mascarar_segredos
from escritorio.dados.models import CollectedAd, NicheSignal, TrendingTopic

logger = logging.getLogger(__name__)

# Erros conhecidos da Graph API (Meta) traduzidos para o dono do escritório.
_META_ERROS = {
    (10, 2332002): "Meta: seu app ainda não tem acesso à API da Biblioteca de Anúncios. "
                   "Conclua as etapas em facebook.com/ads/library/api (confirmação de identidade) e tente de novo.",
    (190, None): "Meta: token inválido ou expirado. Gere um novo e rode o setx de novo.",
    (100, None): "Meta: parâmetro recusado pela API",
}


def erro_http_legivel(resp: httpx.Response) -> str:
    """Mensagem curta para um 4xx, sem a URL (que pode carregar o token)."""
    try:
        erro = resp.json().get("error") or {}
    except Exception:
        erro = {}
    if isinstance(erro, dict) and erro:
        codigo, sub = erro.get("code"), erro.get("error_subcode")
        conhecido = _META_ERROS.get((codigo, sub)) or _META_ERROS.get((codigo, None))
        detalhe = mascarar_segredos(str(erro.get("message", "")))[:200]
        if conhecido:
            texto = conhecido if (codigo, sub) in _META_ERROS else f"{conhecido} ({detalhe})"
        else:
            texto = f"{detalhe or 'erro sem descrição'}"
        return f"HTTP {resp.status_code}: {texto} [código {codigo}/{sub}]"
    return f"HTTP {resp.status_code}: {mascarar_segredos(resp.text[:200]) or 'sem corpo'}"


class CollectorFormatError(Exception):
    """Erro quando a resposta não é JSON válido."""
    def __init__(self, message: str, body_preview: str = ""):
        super().__init__(message)
        self.body_preview = body_preview


class CollectorAuthError(Exception):
    """Erro de autenticação (401/403) - token inválido ou expirado."""
    def __init__(self, message: str = "Token inválido ou expirado"):
        super().__init__(message)


@dataclass(slots=True)
class CollectorResult:
    """Resultado padronizado de uma coleta."""
    ads: list[CollectedAd]
    niche_signals: list[NicheSignal]
    trending_topics: list[TrendingTopic]
    errors: list[str]
    raw_count: int
    collected_at: datetime

    def __init__(self) -> None:
        self.ads = []
        self.niche_signals = []
        self.trending_topics = []
        self.errors = []
        self.raw_count = 0
        self.collected_at = datetime.now(timezone.utc)


def make_ad_id(source: str, advertiser: str, creative_id: str, date_str: str | None = None) -> str:
    """Gera ID determinístico para deduplicação."""
    if date_str is None:
        date_str = datetime.now(timezone.utc).date().isoformat()
    base = f"{source}|{advertiser}|{creative_id}|{date_str}"
    return hashlib.sha256(base.encode()).hexdigest()[:24]


def make_niche_id(niche: str) -> str:
    """ID normalizado do nicho."""
    slug = niche.lower().strip().replace(" ", "-").replace("/", "-")
    return hashlib.sha256(slug.encode()).hexdigest()[:16]


def make_topic_id(source: str, term: str) -> str:
    """ID determinístico para trending topic."""
    base = f"{source}|{term.lower().strip()}|{datetime.now(timezone.utc).date().isoformat()}"
    return hashlib.sha256(base.encode()).hexdigest()[:24]


def normalize_niche(raw: str) -> str:
    """Normaliza nome de nicho para agregação."""
    niche = raw.strip()
    mappings = {
        "inglês": "Inglês",
        "ingles": "Inglês",
        "english": "Inglês",
        "espanhol": "Espanhol",
        "emagrecimento": "Emagrecimento",
        "perder peso": "Emagrecimento",
        "finanças": "Finanças",
        "financas": "Finanças",
        "investimentos": "Finanças",
        "renda extra": "Renda Extra",
        "afiliado": "Afiliado/Marketing Digital",
        "marketing digital": "Afiliado/Marketing Digital",
        "tráfego pago": "Tráfego Pago",
        "trafego pago": "Tráfego Pago",
        "dropshipping": "Dropshipping/E-commerce",
        "ecommerce": "Dropshipping/E-commerce",
        "e-commerce": "Dropshipping/E-commerce",
        "ia": "Inteligência Artificial",
        "inteligência artificial": "Inteligência Artificial",
        "chatgpt": "Inteligência Artificial",
        "prompt": "Inteligência Artificial",
        "automação": "Automação/No-Code",
        "automacao": "Automação/No-Code",
        "n8n": "Automação/No-Code",
        "make": "Automação/No-Code",
        "plr": "PLR/MRR",
        "mrr": "PLR/MRR",
        "direitos de revenda": "PLR/MRR",
        "canva": "Design/Canva",
        "notion": "Produtividade/Notion",
    }
    return mappings.get(niche.lower(), niche.title())


def estimate_ticket_from_text(text: str) -> float:
    """Estima ticket baseado em palavras-chave no texto."""
    text_lower = text.lower()
    if any(kw in text_lower for kw in ["high ticket", "r$ 1.000", "r$ 2.000", "r$ 3.000", "r$ 5.000", "r$ 10.000", "mentoria", "mastermind", "acompanhamento", "consultoria"]):
        return 1500.0
    if any(kw in text_lower for kw in ["r$ 497", "r$ 697", "r$ 997", "r$ 1.497", "webinário", "workshop", "imersão", "imersao"]):
        return 697.0
    if any(kw in text_lower for kw in ["r$ 27", "r$ 37", "r$ 47", "r$ 67", "r$ 97", "r$ 147", "r$ 197", "bump", "order bump", "upsell", "tripwire", "slo"]):
        return 97.0
    if any(kw in text_lower for kw in ["plr", "mrr", "direitos de revenda", "revenda", "pacote pronto", "entrega imediata"]):
        return 47.0
    return 0.0


def detect_format(text: str) -> str:
    """Detecta formato do criativo pelo texto."""
    text_lower = text.lower()
    if any(kw in text_lower for kw in ["vsl", "vídeo de vendas", "video de vendas", "assista", "veja o vídeo"]):
        return "VSL"
    if any(kw in text_lower for kw in ["carrossel", "carousel", "slide", "antes/depois", "antes e depois"]):
        return "Carrossel"
    if any(kw in text_lower for kw in ["ugc", "pov", "day in the life", "minha rotina", "testei", "comprei"]):
        return "UGC"
    if any(kw in text_lower for kw in ["spark ads", "whitelisting", "creator", "parceria"]):
        return "Spark Ads"
    if any(kw in text_lower for kw in ["stitch", "dueto", "respondendo", "me perguntaram"]):
        return "Stitch/Dueto"
    if any(kw in text_lower for kw in ["reenvelope", "reenvelope"]):
        return "Reels/Shorts"
    return "Não identificado"


def detect_commercial_intent(term: str) -> bool:
    """Verifica se termo tem intenção comercial."""
    commercial_keywords = [
        "curso", "como", "comprar", "preço", "preco", "valor", "onde comprar",
        "treinamento", "mentoria", "consultoria", "ebook", "pdf", "download",
        "grátis", "gratis", "cupom", "desconto", "promoção", "promocao",
        "app", "aplicativo", "software", "ferramenta", "plataforma",
        "afiliado", "ganhar dinheiro", "renda extra", "trabalhar em casa"
    ]
    term_lower = term.lower()
    return any(kw in term_lower for kw in commercial_keywords)


class CollectorBase(ABC):
    """Classe base para todos os coletores."""

    def __init__(self, source_name: str, rate_limit_seconds: float = 1.0) -> None:
        self.source_name = source_name
        self.rate_limit_seconds = rate_limit_seconds
        self._last_call = 0.0
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        """Retorna cliente HTTP assíncrono compartilhado (lazy init)."""
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(20.0, connect=5.0),
                headers={
                    "User-Agent": "EscritorioDeOfertas/1.0 (+uso local)",
                    "Accept": "application/json",
                },
            )
        return self._client

    async def aclose(self) -> None:
        """Fecha o cliente HTTP. Deve ser chamado no shutdown."""
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _rate_limit(self) -> None:
        import asyncio
        import time
        elapsed = time.monotonic() - self._last_call
        if elapsed < self.rate_limit_seconds:
            await asyncio.sleep(self.rate_limit_seconds - elapsed)
        self._last_call = time.monotonic()

    @abstractmethod
    async def collect(self) -> CollectorResult:
        """Executa a coleta e retorna resultado padronizado."""
        pass

    async def _get_json(
        self,
        url: str,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> Any:
        """GET com retry exponencial + jitter para 429/5xx/erros de conexão.
        401/403 -> CollectorAuthError (não retry).
        429/5xx/conn -> retry com backoff + jitter.
        Outros 4xx -> CollectorFormatError (não retry).
        """
        client = self._get_client()
        await self._rate_limit()

        max_attempts = 3
        base_delay = 1.0

        for attempt in range(1, max_attempts + 1):
            try:
                merged_headers = dict(client.headers)
                if headers:
                    merged_headers.update(headers)

                resp = await client.get(url, params=params, headers=merged_headers)

                # 401/403 - Auth error: não retry, levanta exceção específica
                if resp.status_code in (401, 403):
                    raise CollectorAuthError(f"Autenticação falhou ({resp.status_code}): token inválido ou expirado")

                # 429 - Rate limited: respeita Retry-After se houver
                if resp.status_code == 429:
                    retry_after = resp.headers.get("Retry-After")
                    delay = float(retry_after) if retry_after and retry_after.isdigit() else base_delay * (2 ** (attempt - 1))
                    import asyncio
                    import random
                    if attempt < max_attempts:
                        await asyncio.sleep(delay + random.uniform(0, 0.5))
                        continue
                    # Última tentativa: não dorme, levanta erro
                    resp.raise_for_status()

                # 5xx - Server error: retry com backoff
                if 500 <= resp.status_code < 600:
                    if attempt < max_attempts:
                        import asyncio
                        import random
                        delay = base_delay * (2 ** (attempt - 1)) + random.uniform(0, 0.5)
                        await asyncio.sleep(delay)
                        continue
                    resp.raise_for_status()

                # Outros 4xx: não tenta de novo (mensagem do serviço, sem a URL)
                if 400 <= resp.status_code < 500:
                    raise CollectorFormatError(erro_http_legivel(resp), body_preview=mascarar_segredos(resp.text[:300]))

                # Verifica content-type e parse JSON
                content_type = resp.headers.get("content-type", "")
                if "application/json" not in content_type:
                    body_preview = resp.text[:200]
                    raise CollectorFormatError(
                        f"Resposta não é JSON (content-type: {content_type})",
                        body_preview=body_preview,
                    )

                return resp.json()

            except httpx.RequestError as exc:
                # Erro de conexão/timeout: retry
                if attempt < max_attempts:
                    import asyncio
                    import random
                    delay = base_delay * (2 ** (attempt - 1)) + random.uniform(0, 0.5)
                    await asyncio.sleep(delay)
                    continue
                raise CollectorFormatError(mascarar_segredos(f"Erro de conexão: {exc}")) from exc
            except (CollectorFormatError, CollectorAuthError):
                raise
            except Exception as exc:
                # Qualquer outro erro: não tenta de novo
                raise CollectorFormatError(mascarar_segredos(f"Erro inesperado: {exc}")) from exc

        # Nunca deve chegar aqui
        raise CollectorFormatError("Máximo de tentativas excedido")

    async def _post_json(
        self,
        url: str,
        data: dict[str, Any] | None = None,
        json_data: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """POST com retry exponencial + jitter para 429/5xx/erros de conexão.
        401/403 -> CollectorAuthError (não retry).
        429/5xx/conn -> retry com backoff + jitter.
        Outros 4xx -> CollectorFormatError (não retry).
        """
        client = self._get_client()
        await self._rate_limit()

        max_attempts = 3
        base_delay = 1.0

        for attempt in range(1, max_attempts + 1):
            try:
                merged_headers = dict(client.headers)
                if headers:
                    merged_headers.update(headers)

                resp = await client.post(url, params=params, data=data, json=json_data, headers=merged_headers)

                # 401/403 - Auth error: não retry, levanta exceção específica
                if resp.status_code in (401, 403):
                    raise CollectorAuthError(f"Autenticação falhou ({resp.status_code}): token inválido ou expirado")

                # 429 - Rate limited: respeita Retry-After se houver
                if resp.status_code == 429:
                    retry_after = resp.headers.get("Retry-After")
                    delay = float(retry_after) if retry_after and retry_after.isdigit() else base_delay * (2 ** (attempt - 1))
                    import asyncio
                    import random
                    if attempt < max_attempts:
                        await asyncio.sleep(delay + random.uniform(0, 0.5))
                        continue
                    # Última tentativa: não dorme, levanta erro
                    resp.raise_for_status()

                # 5xx - Server error: retry com backoff
                if 500 <= resp.status_code < 600:
                    if attempt < max_attempts:
                        import asyncio
                        import random
                        delay = base_delay * (2 ** (attempt - 1)) + random.uniform(0, 0.5)
                        await asyncio.sleep(delay)
                        continue
                    resp.raise_for_status()

                # Outros 4xx: não tenta de novo (mensagem do serviço, sem a URL)
                if 400 <= resp.status_code < 500:
                    raise CollectorFormatError(erro_http_legivel(resp), body_preview=mascarar_segredos(resp.text[:300]))

                # Verifica content-type e parse JSON
                content_type = resp.headers.get("content-type", "")
                if "application/json" not in content_type:
                    body_preview = resp.text[:200]
                    raise CollectorFormatError(
                        f"Resposta não é JSON (content-type: {content_type})",
                        body_preview=body_preview,
                    )

                return resp.json()

            except httpx.RequestError as exc:
                # Erro de conexão/timeout: retry
                if attempt < max_attempts:
                    import asyncio
                    import random
                    delay = base_delay * (2 ** (attempt - 1)) + random.uniform(0, 0.5)
                    await asyncio.sleep(delay)
                    continue
                raise CollectorFormatError(mascarar_segredos(f"Erro de conexão: {exc}")) from exc
            except (CollectorFormatError, CollectorAuthError):
                raise
            except Exception as exc:
                # Qualquer outro erro: não tenta de novo
                raise CollectorFormatError(mascarar_segredos(f"Erro inesperado: {exc}")) from exc

        # Nunca deve chegar aqui
        raise CollectorFormatError("Máximo de tentativas excedido")

    def _create_ad(
        self,
        advertiser: str,
        creative_id: str,
        niche: str,
        hook: str,
        cta: str,
        scale_signal: str,
        lp_url: str,
        ad_url: str,
        raw_payload: dict[str, Any],
        ticket_estimate: float = 0.0,
        format_: str = "",
    ) -> CollectedAd:
        """Cria CollectedAd com ID deduplicado."""
        niche_norm = normalize_niche(niche)
        if not ticket_estimate:
            ticket_estimate = estimate_ticket_from_text(f"{hook} {cta} {scale_signal}")
        if not format_:
            format_ = detect_format(f"{hook} {cta} {scale_signal}")

        ad_id = make_ad_id(self.source_name, advertiser, creative_id)

        # Serializa raw_payload como JSON string (truncado em 20KB)
        raw_json = json.dumps(raw_payload, ensure_ascii=False, default=str)
        if len(raw_json) > 20000:
            raw_json = raw_json[:20000] + "... [truncated]"

        return CollectedAd(
            id=ad_id,
            source=self.source_name,
            advertiser=advertiser,
            niche=niche_norm,
            ticket_estimate=ticket_estimate,
            format=format_,
            hook=hook[:500],
            cta=cta[:200],
            scale_signal=scale_signal[:500],
            lp_url=lp_url,
            ad_url=ad_url,
            raw_payload=raw_json,
        )

    def _create_niche_signal(
        self,
        niche: str,
        category: str,
        heat_score: float,
        ad_count: int,
        sources: list[str],
        advertisers: list[str],
        avg_ticket: float,
        formats: list[str],
        hooks: list[str],
        ctas: list[str],
    ) -> NicheSignal:
        niche_norm = normalize_niche(niche)
        return NicheSignal(
            id=make_niche_id(niche_norm),
            niche=niche_norm,
            category=category,
            heat_score=min(100.0, heat_score),
            ad_count_7d=ad_count,
            top_sources=str(sources),
            top_advertisers=str(advertisers[:10]),
            avg_ticket_estimate=avg_ticket,
            common_formats=str(formats[:10]),
            common_hooks=str(hooks[:10]),
            common_ctas=str(ctas[:10]),
        )

    def _create_trending_topic(
        self,
        term: str,
        category: str,
        growth_pct: float,
        search_volume: int,
        related_terms: list[str],
    ) -> TrendingTopic:
        return TrendingTopic(
            id=make_topic_id(self.source_name, term),
            source=self.source_name,
            term=term,
            category=category,
            growth_pct=growth_pct,
            search_volume=search_volume,
            commercial_intent=detect_commercial_intent(term),
            related_terms=str(related_terms[:10]),
        )

    def _error_result(self, msg: str) -> CollectorResult:
        result = CollectorResult()
        result.errors.append(msg)
        return result


# Categoria de cada nicho. Antes havia 4 cópias idênticas deste mapa
# (meta_ads, tiktok_cc, hotmart e tendencias_real).
NICHE_CATEGORIES: dict[str, str] = {
    "Inglês": "educacao",
    "Espanhol": "educacao",
    "Emagrecimento": "saude",
    "Finanças": "financas",
    "Renda Extra": "financas",
    "Afiliado/Marketing Digital": "negocios",
    "Tráfego Pago": "negocios",
    "Dropshipping/E-commerce": "negocios",
    "Inteligência Artificial": "tecnologia",
    "Automação/No-Code": "tecnologia",
    "PLR/MRR": "negocios",
    "Design/Canva": "tecnologia",
    "Produtividade/Notion": "produtividade",
    "Saúde/Estética": "saude",
    "Relacionamento": "comportamento",
    "Concursos/Público": "educacao",
}


def guess_category(niche: str) -> str:
    return NICHE_CATEGORIES.get(niche, "geral")
