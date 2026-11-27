"""Coletor Hotmart — Minhas Vendas (API Oficial).

NOTA: A API oficial da Hotmart (read_products/read_sales) dá dados da CONTA do usuário
(produtos e vendas dele), NÃO o ranking do marketplace.

Este coletor foca em métricas próprias. O acesso ao marketplace público (ranking)
é controlado pela flag `coletores_publicos_habilitados` e usa endpoints não-oficiais.
"""

from __future__ import annotations

import base64
import logging
import os
from datetime import datetime, timezone

from .base import (
    CollectorBase,
    CollectorFormatError,
    CollectorResult,
    guess_category,
)

logger = logging.getLogger(__name__)

HOTMART_API = "https://developers.hotmart.com"
HOTMART_PRODUTOS = f"{HOTMART_API}/products/api/v1/products"
HOTMART_VENDAS = f"{HOTMART_API}/payments/api/v1/sales/history"
HOTMART_TOKEN_URL = "https://api-sec-vlc.hotmart.com/security/oauth/token"
HOTMART_MARKETPLACE = "https://www.hotmart.com/marketplace"


class HotmartCollector(CollectorBase):
    """Coleta produtos e vendas da PRÓPRIA conta Hotmart via API OAuth2.
    
    Para ranking de marketplace (fonte não-oficial), use coletores_publicos_habilitados.
    """

    def __init__(
        self,
        client_id: str | None = None,
        client_secret: str | None = None,
        use_public: bool = False,  # Desligado por padrão - requer flag explícita
        max_pages: int = 5,
    ) -> None:
        super().__init__("hotmart", rate_limit_seconds=1.5)
        self.client_id = client_id or os.getenv("HOTMART_CLIENT_ID")
        self.client_secret = client_secret or os.getenv("HOTMART_CLIENT_SECRET")
        self.use_public = use_public
        self.max_pages = max_pages
        self._access_token: str | None = None
        self._token_expires: float = 0

    async def collect(self) -> CollectorResult:
        result = CollectorResult()

        # 1. API Oficial (minhas vendas/produtos) - sempre tenta se tem credenciais
        if self.client_id and self.client_secret:
            api_result = await self._collect_via_api()
            result.ads.extend(api_result.ads)
            result.niche_signals.extend(api_result.niche_signals)
            result.errors.extend(api_result.errors)
            result.raw_count += api_result.raw_count

        # 2. Marketplace público (ranking) - SÓ se flag habilitada
        if self.use_public:
            public_result = await self._collect_public()
            result.ads.extend(public_result.ads)
            result.niche_signals.extend(public_result.niche_signals)
            result.errors.extend(public_result.errors)
            result.raw_count += public_result.raw_count

        return result

    async def _collect_via_api(self) -> CollectorResult:
        """Coleta via API oficial: produtos da conta e vendas (métricas próprias)."""
        result = CollectorResult()

        try:
            token = await self._get_access_token()
            if not token:
                result.errors.append("Falha ao obter token Hotmart")
                return result

            headers = {"Authorization": f"Bearer {token}"}

            # Buscar produtos do criador (a API devolve a lista em "items")
            products_data = await self._get_json(HOTMART_PRODUTOS, params={"max_results": 50}, headers=headers)
            products = _itens(products_data)

            if products:
                logger.info(f"Hotmart API: {len(products)} produtos da conta")
                return self._parse_own_products(products, result)

            # Se não tem produtos, buscar vendas recentes
            sales_data = await self._get_json(HOTMART_VENDAS, params={"max_results": 100}, headers=headers)
            sales = _itens(sales_data)

            if sales:
                logger.info(f"Hotmart API: {len(sales)} vendas recentes")
                return self._parse_sales(sales, result)

            logger.info("Hotmart API: conectado, mas a conta não tem produtos nem vendas")
            return result

        except CollectorFormatError as exc:
            logger.warning("Hotmart API format error: %s | body: %s", exc, exc.body_preview)
            result.errors.append(f"API formato: {exc}")
            return result
        except Exception as exc:
            logger.exception("Erro Hotmart API")
            result.errors.append(f"API error: {exc}")
            return result

    async def _collect_public(self) -> CollectorResult:
        """Scrape do marketplace público (FONTE NÃO OFICIAL - controlado por flag)."""
        result = CollectorResult()

        try:
            search_url = "https://www.hotmart.com/marketplace/api/v1/products/search"
            params = {
                "sort": "TOP_SELLERS",
                "page": 0,
                "size": 50,
                "locale": "pt_BR",
            }
            headers = {
                "User-Agent": "EscritorioDeOfertas/1.0 (+uso local)",
                "Accept": "application/json",
                "Referer": "https://www.hotmart.com/marketplace",
            }

            data = await self._get_json(search_url, params=params, headers=headers)
            products = data.get("content", []) or data.get("products", [])
            logger.info(f"Hotmart público: {len(products)} produtos")
            return self._parse_products(products, result)

        except CollectorFormatError as exc:
            logger.warning("Hotmart público format error: %s | body: %s", exc, exc.body_preview)
            result.errors.append(f"Público formato: {exc}")
            return result
        except Exception as exc:
            logger.exception("Erro Hotmart público")
            result.errors.append(f"Público error: {exc}")
            return result

    def _parse_own_products(self, products: list[dict], result: CollectorResult) -> CollectorResult:
        """Parseia produtos da PRÓPRIA conta (métricas reais)."""
        niche_groups: dict[str, list[dict]] = {}

        for prod in products:
            name = prod.get("name") or prod.get("title") or "Sem nome"
            price = float(prod.get("price", 0) or 0)
            niche = prod.get("category") or prod.get("subCategory") or self._guess_niche(name)
            creator = prod.get("creatorName") or "Minha Conta"
            product_id = str(prod.get("id") or prod.get("productId") or name)
            url = prod.get("url") or f"https://www.hotmart.com/product/{product_id}"

            hook = name
            cta = "Ver produto"
            scale_signal = f"Preço: R$ {price:.2f} (meu produto)"

            collected_ad = self._create_ad(
                advertiser=creator,
                creative_id=product_id,
                niche=niche,
                hook=hook[:500],
                cta=cta[:200],
                scale_signal=scale_signal,
                lp_url=url,
                ad_url=url,
                raw_payload=prod,
                ticket_estimate=price,
            )
            result.ads.append(collected_ad)
            result.raw_count += 1

            niche_groups.setdefault(niche, []).append(prod)

        # Sinais de nicho baseados nos próprios produtos
        for niche, prods in niche_groups.items():
            if len(prods) >= 1:
                avg_price = sum(float(p.get("price", 0) or 0) for p in prods) / len(prods)
                signal = self._create_niche_signal(
                    niche=niche,
                    category=self._guess_category(niche),
                    heat_score=min(100.0, len(prods) * 15.0),
                    ad_count=len(prods),
                    sources=["hotmart_own"],
                    advertisers=["Minha Conta"],
                    avg_ticket=avg_price,
                    formats=["Meu Produto"],
                    hooks=[p.get("name", "")[:100] for p in prods[:5]],
                    ctas=["Ver produto"] * min(5, len(prods)),
                )
                result.niche_signals.append(signal)

        return result

    def _parse_sales(self, sales: list[dict], result: CollectorResult) -> CollectorResult:
        """Parseia vendas recentes para métricas (CPA, ROAS, etc.)."""
        # Apenas registra como anúncios para métricas
        for sale in sales:
            product_name = sale.get("product", {}).get("name", "Produto")
            value = float(sale.get("value", 0) or 0)
            commission = float(sale.get("commission", 0) or 0)
            niche = self._guess_niche(product_name)

            creative_id = f"sale_{sale.get('id', '')}"
            hook = f"Venda: {product_name} - R$ {value:.2f}"
            cta = "Ver detalhes"
            scale_signal = f"Comissão: R$ {commission:.2f}"

            collected_ad = self._create_ad(
                advertiser="Minhas Vendas",
                creative_id=creative_id,
                niche=niche,
                hook=hook[:500],
                cta=cta[:200],
                scale_signal=scale_signal,
                lp_url="",
                ad_url="",
                raw_payload=sale,
                ticket_estimate=value,
            )
            result.ads.append(collected_ad)
            result.raw_count += 1

        return result

    def _parse_products(self, products: list[dict], result: CollectorResult) -> CollectorResult:
        """Parseia produtos do marketplace público (ranking)."""
        niche_groups: dict[str, list[dict]] = {}

        for prod in products:
            name = prod.get("name") or prod.get("title") or prod.get("productName") or "Sem nome"
            price = float(prod.get("price") or prod.get("salesPrice") or prod.get("priceInCents", 0) / 100)
            niche = prod.get("category") or prod.get("subCategory") or prod.get("niche") or self._guess_niche(name)
            gravity = prod.get("gravity") or prod.get("conversionRate") or prod.get("popularity") or 0
            creator = prod.get("creatorName") or prod.get("author") or prod.get("owner") or "Desconhecido"
            product_id = str(prod.get("id") or prod.get("productId") or prod.get("slug") or name)
            url = prod.get("url") or prod.get("salesPageUrl") or f"https://www.hotmart.com/product/{product_id}"

            hook = name
            cta = "Quero acesso" if price > 0 else "Acessar grátis"
            scale_signal = f"Gravity: {gravity}" if gravity else f"Preço: R$ {price:.2f}"

            collected_ad = self._create_ad(
                advertiser=creator,
                creative_id=product_id,
                niche=niche,
                hook=hook[:500],
                cta=cta[:200],
                scale_signal=scale_signal,
                lp_url=url,
                ad_url=url,
                raw_payload=prod,
                ticket_estimate=price,
            )
            result.ads.append(collected_ad)
            result.raw_count += 1

            niche_groups.setdefault(niche, []).append(prod)

        for niche, prods in niche_groups.items():
            if len(prods) >= 2:
                avg_price = sum(float(p.get("price") or p.get("salesPrice") or 0) for p in prods) / len(prods)
                signal = self._create_niche_signal(
                    niche=niche,
                    category=self._guess_category(niche),
                    heat_score=min(100.0, len(prods) * 10.0),
                    ad_count=len(prods),
                    sources=["hotmart_public"],
                    advertisers=list(set(p.get("creatorName", "") for p in prods if p.get("creatorName"))),
                    avg_ticket=avg_price,
                    formats=["VSL", "Página de Vendas"],
                    hooks=[p.get("name", "")[:100] for p in prods[:5]],
                    ctas=["Quero acesso"] * min(5, len(prods)),
                )
                result.niche_signals.append(signal)

        return result

    def _guess_niche(self, text: str) -> str:
        text_lower = text.lower()
        niche_keywords = {
            "Inglês": ["inglês", "ingles", "english", "fluência", "fluencia", "falar inglês", "ingles fluente"],
            "Espanhol": ["espanhol", "spanish"],
            "Emagrecimento": ["emagrecer", "perder peso", "barriga", "dieta", "jejum", "low carb", "keto", "detox"],
            "Finanças": ["investir", "ações", "acoes", "fii", "renda fixa", "bolsa", "dividendos", "dinheiro", "riqueza"],
            "Renda Extra": ["renda extra", "ganhar dinheiro", "trabalhar em casa", "home office", "freelancer", "renda passiva"],
            "Afiliado/Marketing Digital": ["afiliado", "hotmart", "monetizze", "eduzz", "tráfego", "trafego", "copy", "funil", "vsl", "venda online"],
            "Tráfego Pago": ["tráfego pago", "trafego pago", "facebook ads", "google ads", "tiktok ads", "gestor de tráfego"],
            "Dropshipping/E-commerce": ["dropshipping", "shopify", "ecommerce", "e-commerce", "loja virtual", "produto vencedor", "fornecedor"],
            "Inteligência Artificial": ["ia", "inteligência artificial", "chatgpt", "prompt", "midjourney", "automação", "automacao", "agentes ia"],
            "Automação/No-Code": ["n8n", "make", "zapier", "no-code", "nocode", "workflow", "automatizar"],
            "PLR/MRR": ["plr", "mrr", "direitos de revenda", "revenda", "pacote pronto", "entrega imediata", "produtos digitais"],
            "Design/Canva": ["canva", "design", "criar posts", "social media", "identidade visual", "posts prontos", "templates"],
            "Produtividade/Notion": ["notion", "produtividade", "organização", "organizacao", "segundo cérebro", "second brain", "gestão de tempo"],
            "Saúde/Estética": ["pele", "cabelo", "rugas", "colágeno", "colageno", "skincare", "anti-idade", "antiidade", "beleza", "estética"],
            "Relacionamento": ["conquista", "namoro", "relacionamento", "sedução", "seducao", "reconquistar", "ex volta"],
            "Concursos/Público": ["concurso", "público", "publico", "estudar", "aprovação", "aprovacao", "carreira pública"],
        }
        for niche, keywords in niche_keywords.items():
            if any(kw in text_lower for kw in keywords):
                return niche
        return "Geral"

    def _guess_category(self, niche: str) -> str:
        return guess_category(niche)

    async def _get_access_token(self) -> str | None:
        """OAuth2 Client Credentials para Hotmart API."""
        if self._access_token and datetime.now(timezone.utc).timestamp() < self._token_expires - 60:
            return self._access_token

        if not self.client_id or not self.client_secret:
            return None

        try:
            # Formato da documentação da Hotmart: credenciais na query + cabeçalho Basic.
            basic = base64.b64encode(f"{self.client_id}:{self.client_secret}".encode()).decode()
            data = await self._post_json(
                HOTMART_TOKEN_URL,
                params={
                    "grant_type": "client_credentials",
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                },
                headers={"Authorization": f"Basic {basic}", "Accept": "application/json"},
            )
            self._access_token = data.get("access_token")
            expires_in = data.get("expires_in", 3600)
            self._token_expires = datetime.now(timezone.utc).timestamp() + expires_in
            return self._access_token
        except CollectorFormatError as exc:
            logger.warning("Erro ao obter token Hotmart: %s | body: %s", exc, exc.body_preview)
            return None
        except Exception:
            logger.exception("Erro ao obter token Hotmart")
            return None


def _itens(dados: object) -> list[dict]:
    """A API nova usa "items"; versões antigas usavam "content"/"products"."""
    if not isinstance(dados, dict):
        return []
    for chave in ("items", "content", "products"):
        valor = dados.get(chave)
        if isinstance(valor, list):
            return [v for v in valor if isinstance(v, dict)]
    return []
