"""COLETOR do agente NSI: lê a página da oferta e extrai o que dá para extrair.

Trabalho determinístico sobre o HTML: sem IA, sem invenção. Cada número sai
com a etiqueta de origem (medido / informado / estimado / indisponível).

O que o coletor procura:

- preço e preço original (meta tags, JSON-LD, texto com R$);
- nome do produto (og:title, title, JSON-LD);
- plataforma de checkout e stack (scripts, tags);
- pixels e tags de rastreamento (gtag, facebook, TikTok, UTM);
- UTMs observadas na URL;
- garantia, urgência, prova social (padrões de texto);
- CNPJ, contatos, políticas e avisos legais;
- links de funil (carrinho, checkout, obrigado).

Limitação registrada de propósito: pixel carregado por GTM ou por script de
web pixel pode não aparecer no HTML — isso vai para ``limitacoes``.
"""

from __future__ import annotations

import html
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from ..ia.nsi_fetcher import (
    ErroFetcher,
    FetcherSeguro,
    RespostaPagina,
    UrlInvalida,
    diagnosticar_resposta,
    mensagem_motivo,
)
from ..ia.nsi_schema import FichaOferta, Medidor

logger = logging.getLogger(__name__)

# ===== padrões =====

_RE_PRECO = re.compile(r"R\$\s*([\d]{1,3}(?:\.\d{3})*(?:,\d{2})?|\d+(?:[.,]\d{2})?)")
_RE_PRECO_ANTES = re.compile(
    r"(?:de\s+)?R\$\s*([\d]{1,3}(?:\.\d{3})*(?:,\d{2})?|\d+(?:[.,]\d{2})?)\s*"
    r"(?=(?:por|de\s+R\$)\s*R\$)",
    re.IGNORECASE,
)
_RE_CNPJ = re.compile(r"\b\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}\b")
_RE_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_RE_TEL = re.compile(r"(?:\+?55\s*)?(?:\(?\d{2}\)?[\s.-]?)?9?\d{4}[\s.-]?\d{4}\b")
# A garantia para no fim da frase: "Garantia de 7 dias. Últimas 10 vagas."
# não pode virar uma frase só.
_RE_GARANTIA = re.compile(r"garantia[^.\n]{0,80}", re.IGNORECASE)
_RE_URGENCIA = re.compile(
    r"([uú]ltim[ao]s?\s+\d+\s+(vagas|unidades|lugares)|s[oó]\s+(hoje|at[ée])|"
    r"acaba\s+(hoje|em\s+\d+\s*dias?)|oferta\s+(rel[aâ]mpago|limitada)|por\s+tempo\s+limitado)",
    re.IGNORECASE,
)
_RE_PROVA_SOCIAL = re.compile(
    r"(\d+[\.\d]*\s+(alunos|clientes|compras|vendas|pessoas)\s+(já\s+)?(conquistaram|compraram|"
    r"confiaram)|mais\s+de\s+\d+[\.\d]*\s+(alunos|clientes|vendas))",
    re.IGNORECASE,
)
_RE_META = re.compile(
    r"<meta[^>]+(?:property|name)\s*=\s*[\"']([^\"']+)[\"'][^>]*content\s*=\s*[\"']([^\"']*)[\"']",
    re.IGNORECASE,
)
_RE_META_INVERTIDO = re.compile(
    r"<meta[^>]+content\s*=\s*[\"']([^\"']*)[\"'][^>]*(?:property|name)\s*=\s*[\"']([^\"']+)[\"']",
    re.IGNORECASE,
)
_RE_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_RE_LINK = re.compile(r"<a[^>]+href\s*=\s*[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", re.IGNORECASE | re.DOTALL)
_RE_SCRIPT = re.compile(r"<script[^>]+src\s*=\s*[\"']([^\"']+)[\"']", re.IGNORECASE)
_RE_JSONLD = re.compile(
    r"<script[^>]+type\s*=\s*[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)
_RE_SCRIPT_INLINE = re.compile(r"<script[^>]*>(.*?)</script>", re.IGNORECASE | re.DOTALL)
_RE_TAG = re.compile(r"<[^>]+>", re.DOTALL)
_RE_ESPACO = re.compile(r"\s+")

# Textos que indicam um link de funil.
PALAVRAS_CARRINHO = ("carrinho", "cart", "comprar", "buy now", "adicionar ao carrinho", "checkout")
PALAVRAS_CHECKOUT = ("checkout", "finalizar", "pagar", "payment", "comprar agora", "buy now")
PALAVRAS_OBRIGADO = ("obrigado", "obrigada", "thank you", "thanks", "purchase", "pedido confirmado")
PALAVRAS_POLITICA = (
    "privacidade", "politica de privacidade", "terms", "termos", "reembolso", "refund",
    "devolucao", "garantia", "politica",
)

# Sinais de pixel/rastreio no HTML.
SINAIS_PIXEL: tuple[tuple[str, str], ...] = (
    ("googletagmanager.com/gtag/js", "Google Tag Manager (gtag)"),
    ("googletagmanager.com/gtm.js", "Google Tag Manager (GTM)"),
    ("google-analytics.com", "Google Analytics"),
    ("connect.facebook.net", "Meta Pixel"),
    ("facebook.com/tr", "Meta Pixel"),
    ("analytics.tiktok.com", "TikTok Pixel"),
    ("clarity.ms", "Microsoft Clarity"),
    ("hotjar.com", "Hotjar"),
    ("criteo.com", "Criteo"),
    ("taboola.com", "Taboola"),
    ("bing.com/bat", "Microsoft Advertising (Bing UET)"),
)

# Stack detectada por assinatura no HTML.
SINAIS_STACK: tuple[tuple[str, str], ...] = (
    ("kiwify", "Kiwify"),
    ("hotmart", "Hotmart"),
    ("monetizze", "Monetizze"),
    ("eduzz", "Eduzz"),
    ("orbit", "Órbita"),
    ("fuzenix", "Fuzenix"),
    ("clickbank", "ClickBank"),
    ("paypal", "PayPal"),
    ("stripe", "Stripe"),
    ("pagarme", "Pagar.me"),
    ("shopify", "Shopify"),
    ("woocommerce", "WooCommerce"),
    ("wordpress", "WordPress"),
    ("webflow", "Webflow"),
    ("elementor", "Elementor"),
    ("rdstation", "RD Station"),
    ("leadlovers", "LeadLovers"),
    ("kiwify-checkout", "Kiwify"),
)

# Origem de tráfego: (rótulo, padrões de utm/referrer).
ORIGENS_UTM: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("busca paga", ("utm_source=google", "utm_source=bing", "gclid", "fbclid", "msclkid", "ttclid")),
    ("social", ("utm_source=facebook", "utm_source=instagram", "utm_source=tiktok", "utm_source=linkedin",
                "utm_source=twitter", "utm_source=youtube")),
    ("e-mail", ("utm_source=email", "utm_source=newsletter", "utm_medium=email")),
    ("referral", ("utm_source=", "utm_medium=referral")),
    ("busca orgânica", ("utm_medium=organic", "gsc", "google.com/organic")),
    ("display", ("utm_medium=display", "utm_medium=banner", "programmatic")),
)


@dataclass(slots=True)
class ResultadoColeta:
    """Resultado do COLETOR: a ficha e a lista de erros como dados."""

    ficha: FichaOferta | None = None
    erros: list[str] = field(default_factory=list)
    paginas_lidas: int = 0
    cancelado: bool = False
    motivo: str = ""  # motivo da falha (ver nsi_fetcher.MOTIVO_*), vazio quando deu certo

    @property
    def ok(self) -> bool:
        return self.ficha is not None and not self.erros

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "ficha": self.ficha.to_dict() if self.ficha else None,
            "erros": list(self.erros),
            "paginas_lidas": self.paginas_lidas,
            "cancelado": self.cancelado,
        }


def _limpar_html(bruto: str) -> str:
    """Remove tags e scripts, deixando o texto visível."""

    sem_script = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", bruto, flags=re.IGNORECASE | re.DOTALL)
    texto = _RE_TAG.sub(" ", sem_script)
    texto = html.unescape(texto)
    return _RE_ESPACO.sub(" ", texto).strip()


def _numeros_brl(valor: str) -> float:
    """'1.234,56' ou '1234.56' → float."""

    limpo = valor.strip()
    if "," in limpo:
        return float(limpo.replace(".", "").replace(",", "."))
    return float(limpo)


def _metadados(html_bruto: str) -> dict[str, str]:
    achados: dict[str, str] = {}
    for chave, valor in _RE_META.findall(html_bruto):
        achados.setdefault(chave.lower().strip(), html.unescape(valor).strip())
    for valor, chave in _RE_META_INVERTIDO.findall(html_bruto):
        achados.setdefault(chave.lower().strip(), html.unescape(valor).strip())
    return achados


def _jsonld(html_bruto: str) -> list[dict[str, Any]]:
    """Blocos JSON-LD que são dicionários (ignora os que não são)."""

    blocos: list[dict[str, Any]] = []
    for corpo in _RE_JSONLD.findall(html_bruto):
        try:
            dado = json.loads(html.unescape(corpo).strip())
        except (json.JSONDecodeError, ValueError):
            continue
        if isinstance(dado, dict):
            blocos.append(dado)
        elif isinstance(dado, list):
            blocos.extend(item for item in dado if isinstance(item, dict))
    return blocos


def _achatar_jsonld(blocos: list[dict[str, Any]]) -> dict[str, Any]:
    """Achata ``@graph`` e devolve um mapa único com o que interessa."""

    plano: dict[str, Any] = {}
    for bloco in blocos:
        grafo = bloco.get("@graph")
        itens = grafo if isinstance(grafo, list) else [bloco]
        for item in itens:
            if not isinstance(item, dict):
                continue
            for chave, valor in item.items():
                plano.setdefault(chave.lower(), valor)
            oferta = item.get("offers")
            if isinstance(oferta, dict):
                plano.setdefault("offers", oferta)
    return plano


def _nome_oferta(metadados: dict[str, str], jsonld: dict[str, Any], texto: str) -> str:
    for chave in ("og:title", "twitter:title", "product:title"):
        if metadados.get(chave):
            return metadados[chave]
    if jsonld.get("name"):
        return str(jsonld["name"])
    titulo = _RE_TITLE.search(texto)
    if titulo:
        return _RE_ESPACO.sub(" ", html.unescape(titulo.group(1))).strip()
    return ""


def _precos(metadados: dict[str, str], jsonld: dict[str, Any], texto_visivel: str) -> list[float]:
    """Preços candidatos, do mais confiável para o menos."""

    candidatos: list[float] = []

    oferta = jsonld.get("offers")
    if isinstance(oferta, dict):
        preco = oferta.get("price") or oferta.get("lowPrice")
        try:
            if preco is not None:
                candidatos.append(float(preco))
        except (TypeError, ValueError):
            pass
    if metadados.get("product:price:amount"):
        try:
            candidatos.append(float(metadados["product:price:amount"]))
        except ValueError:
            pass

    # Preço riscado: "de R$ 297 por R$ 197" → 297 e 197.
    for bruto in _RE_PRECO_ANTES.findall(texto_visivel):
        try:
            candidatos.append(_numeros_brl(bruto))
        except ValueError:
            continue

    for bruto in _RE_PRECO.findall(texto_visivel):
        try:
            candidatos.append(_numeros_brl(bruto))
        except ValueError:
            continue

    # Só valores plausíveis: evita pegar "R$ 0" ou número de telefone.
    return [valor for valor in candidatos if 0 < valor <= 1_000_000]


def _detectar_stack(html_bruto: str, metadados: dict[str, str]) -> list[str]:
    alvo = html_bruto.lower()
    achados: list[str] = []
    for assinatura, nome in SINAIS_STACK:
        if assinatura in alvo and nome.lower() not in [a.lower() for a in achados]:
            achados.append(nome)
    gerador = metadados.get("generator", "").strip()
    if gerador and gerador.lower() not in [a.lower() for a in achados]:
        achados.append(gerador)
    return sorted(set(achados), key=str.lower)


def _detectar_pixels(html_bruto: str) -> list[str]:
    alvo = html_bruto.lower()
    achados: list[str] = []
    for assinatura, nome in SINAIS_PIXEL:
        if assinatura in alvo and nome not in achados:
            achados.append(nome)
    return achados


def _detectar_tags(html_bruto: str) -> list[str]:
    """Tags de marketing: UTM, cupom, afiliado, pixel de web."""

    alvo = html_bruto.lower()
    achados: list[str] = []
    if "utm_source" in alvo or "utm_campaign" in alvo:
        achados.append("UTM")
    if "affiliate" in alvo or "afiliado" in alvo or "referer" in alvo or "aff_" in alvo:
        achados.append("marcação de afiliado")
    if "gtm" in alvo and "googletagmanager" in alvo:
        achados.append("container GTM")
    if re.search(r"pixel|copixel|webpixel", alvo):
        achados.append("pixel de web")
    if "coupon" in alvo or "cupom" in alvo or "desconto" in alvo:
        achados.append("cupom")
    return achados


def _utms(url: str) -> list[str]:
    consulta = parse_qsl(urlsplit(url).query, keep_blank_values=False)
    return sorted({f"{chave}={valor}" for chave, valor in consulta if chave.lower().startswith("utm_")})


def _origem_trafego(url: str, utms: list[str]) -> list[dict[str, str]]:
    """Classifica a origem pela URL e pelas UTMs observadas."""

    contexto = " ".join(utms).lower()
    achados: list[dict[str, str]] = []
    for rotulo, padroes in ORIGENS_UTM:
        for padrao in padroes:
            if padrao in contexto:
                achados.append({"origem": rotulo, "evidencia": padrao, "fonte": "utm"})
                break
    if not achados and urlsplit(url).netloc:
        achados.append({"origem": "direto", "evidencia": "sem UTM na URL", "fonte": "url"})
    return achados


def _links_funil(html_bruto: str, url_base: str) -> list[dict[str, str]]:
    """Links de carrinho, checkout e página de obrigado."""

    achados: list[dict[str, str]] = []
    vistos: set[str] = set()
    for href, texto in _RE_LINK.findall(html_bruto):
        limpo = html.unescape(href).strip()
        if not limpo or limpo.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        rotulo = _RE_ESPACO.sub(" ", html.unescape(re.sub(r"<[^>]+>", " ", texto))).strip()
        completo = html.unescape(url_base)
        if limpo.lower().startswith(("http://", "https://")):
            completo = limpo
        elif limpo.startswith("/"):
            partes = urlsplit(url_base)
            completo = f"{partes.scheme}://{partes.netloc}{limpo}"
        texto_analisado = f"{limpo.lower()} {rotulo.lower()}"
        tipo = ""
        if any(palavra in texto_analisado for palavra in PALAVRAS_CHECKOUT):
            tipo = "checkout"
        elif any(palavra in texto_analisado for palavra in PALAVRAS_CARRINHO):
            tipo = "carrinho"
        elif any(palavra in texto_analisado for palavra in PALAVRAS_OBRIGADO):
            tipo = "obrigado"
        if not tipo:
            continue
        if completo in vistos:
            continue
        vistos.add(completo)
        achados.append({"tipo": tipo, "url": completo, "rotulo": rotulo})
    return achados


def _garantia(texto_visivel: str) -> str:
    achado = _RE_GARANTIA.search(texto_visivel)
    return achado.group(0).strip() if achado else ""


def _urgencia(texto_visivel: str) -> str:
    achado = _RE_URGENCIA.search(texto_visivel)
    return achado.group(0).strip() if achado else ""


def _prova_social(texto_visivel: str) -> str:
    achado = _RE_PROVA_SOCIAL.search(texto_visivel)
    return achado.group(0).strip() if achado else ""


def _politicas(texto_visivel: str) -> list[str]:
    achados: list[str] = []
    alvo = texto_visivel.lower()
    for palavra in PALAVRAS_POLITICA:
        if palavra in alvo and palavra not in [a.lower() for a in achados]:
            achados.append(palavra)
    return achados


def _avisos_legais(texto_visivel: str) -> list[str]:
    """Trechos que exigem revisão humana (termos, garantias, saúde)."""

    padroes = (
        re.compile(r"resultados?\s+(?:não\s+)?(?:são\s+)?garantid\w*", re.IGNORECASE),
        re.compile(r"consulte\s+(?:um|a)\s+médic\w+", re.IGNORECASE),
        re.compile(r"não\s+(?:é\s+)?(?:diagnóstico|tratamento)\s+médic\w*", re.IGNORECASE),
        re.compile(r"aplicável\s+(?:apenas\s+)?(?:a|para)\s+adultos", re.IGNORECASE),
        re.compile(r"consulte\s+as\s+condições\s+gerais", re.IGNORECASE),
        re.compile(r"sujeito\s+a\s+aprovação", re.IGNORECASE),
    )
    achados: list[str] = []
    for padrao in padroes:
        achado = padrao.search(texto_visivel)
        if achado:
            achados.append(achado.group(0).strip())
    return achados


def _sinais_escala(ficha: FichaOferta, texto_visivel: str) -> list[dict[str, str]]:
    """Sinais de que a oferta já escala (com o que cada um indica)."""

    sinais: list[dict[str, str]] = []
    if ficha.pixels:
        sinais.append({
            "sinal": "pixel de rastreamento instalado",
            "indica": "existe rastreamento de campanha configurado",
            "fonte": "html",
        })
    if any("utm" in tag.lower() for tag in ficha.tags):
        sinais.append({
            "sinal": "UTM/tag de campanha no HTML",
            "indica": "a página recebe ou envia tráfego marcado",
            "fonte": "html",
        })
    if ficha.prova_social.disponivel:
        sinais.append({
            "sinal": f"prova social: {ficha.prova_social.valor}",
            "indica": "a oferta já vendeu para o público",
            "fonte": "html",
        })
    if ficha.urgencia.disponivel:
        sinais.append({
            "sinal": f"urgência: {ficha.urgencia.valor}",
            "indica": "campanha com prazo definido (pode estar no fim)",
            "fonte": "html",
        })
    if ficha.preco.disponivel and ficha.preco_original.disponivel:
        if (ficha.preco.numero or 0) < (ficha.preco_original.numero or 0):
            sinais.append({
                "sinal": "preço promocional sobre o preço original",
                "indica": "estratégia de desconto ativo",
                "fonte": "html",
            })
    if re.search(r"\b(milh(?:ão|ões|es|ar)|milhares)\b", texto_visivel, re.IGNORECASE):
        sinais.append({
            "sinal": "menção a volume grande no texto",
            "indica": "escala já pretendida ou_METIDA — precisa de fonte",
            "fonte": "html",
        })
    return sinais


class ColetorNSI:
    """Busca a página e monta a ficha da oferta."""

    def __init__(self, fetcher: FetcherSeguro | None = None) -> None:
        self.fetcher = fetcher or FetcherSeguro()
        self.medidor = Medidor()

    def coletar(self, url: str, *, observacoes: str = "", parametros: dict[str, Any] | None = None) -> ResultadoColeta:
        """Coleta a oferta. Erros viram dados (``ResultadoColeta.erros``)."""

        resultado = ResultadoColeta()
        try:
            resposta = self.fetcher.buscar(url)
        except UrlInvalida as exc:
            resultado.erros.append(str(exc))
            return resultado
        except ErroFetcher as exc:  # mensagem já legível (timeout, sem internet...)
            logger.warning("Coleta falhou em %s: %s", url, exc)
            resultado.erros.append(str(exc))
            resultado.motivo = exc.motivo
            return resultado
        except Exception as exc:  # rede falhou de outro jeito: vira dado, não exceção solta
            logger.warning("Coleta falhou em %s: %s", url, exc)
            resultado.erros.append(f"Falha ao buscar a página: {exc}")
            return resultado

        resultado.paginas_lidas = 1
        motivo = diagnosticar_resposta(resposta.status, resposta.texto)
        if motivo is not None:
            resultado.erros.append(mensagem_motivo(motivo, resposta.status))
            resultado.motivo = motivo
            return resultado

        ficha = self._extrair(resposta, observacoes, parametros or {})
        resultado.ficha = ficha
        return resultado

    def _extrair(
        self,
        resposta: RespostaPagina,
        observacoes: str,
        parametros: dict[str, Any],
    ) -> FichaOferta:
        html_bruto = resposta.texto
        metadados = _metadados(html_bruto)
        jsonld = _achatar_jsonld(_jsonld(html_bruto))
        texto_visivel = _limpar_html(html_bruto)

        ficha = FichaOferta(
            url=resposta.url,
            url_final=resposta.url_final,
            status_http=resposta.status,
        )

        nome = _nome_oferta(metadados, jsonld, texto_visivel)
        ficha.nome = self.medidor.texto_medido(
            nome, fonte="og:title/title/JSON-LD", nota="sem título" if not nome else ""
        )

        precos = _precos(metadados, jsonld, texto_visivel)
        if precos:
            # O maior preço encontrado é o "de"; o menor é o atual.
            ficha.preco_original = self.medidor.medido(
                max(precos), fonte="HTML (preço riscado ou maior valor encontrado)"
            )
            ficha.preco = self.medidor.medido(
                min(precos), fonte="HTML (menor preço encontrado)"
            )
        else:
            ficha.preco = self.medidor.indisponivel(fonte="página", nota="nenhum preço visível no HTML")
            ficha.preco_original = self.medidor.indisponivel(fonte="página", nota="nenhum preço visível no HTML")

        # Parâmetros do dono têm prioridade: são dados informados por ele.
        for chave, metrica in (("preco", ficha.preco), ("ticket", ficha.preco)):
            if chave in parametros:
                ficha.preco = self.medidor.informado(
                    float(parametros[chave]), fonte="observações do dono", unidade="BRL"
                )
                break

        comissao = parametros.get("comissao")
        if comissao is not None:
            ficha.comissao = self.medidor.informado(
                float(comissao), fonte="observações do dono", unidade="BRL"
            )
        else:
            ficha.comissao = self.medidor.indisponivel(
                fonte="página", nota="a comissão não aparece no HTML público"
            )

        ficha.garantia = self.medidor.texto_medido(
            _garantia(texto_visivel), fonte="texto da página"
        )
        ficha.urgencia = self.medidor.texto_medido(
            _urgencia(texto_visivel), fonte="texto da página"
        )
        ficha.prova_social = self.medidor.texto_medido(
            _prova_social(texto_visivel), fonte="texto da página"
        )
        ficha.stack = _detectar_stack(html_bruto, metadados)
        ficha.pixels = _detectar_pixels(html_bruto)
        ficha.tags = _detectar_tags(html_bruto)
        ficha.utms = _utms(resposta.url_final)
        ficha.cnpj = _RE_CNPJ.search(texto_visivel).group(0) if _RE_CNPJ.search(texto_visivel) else ""
        ficha.contatos = sorted(set(_RE_EMAIL.findall(texto_visivel)))[:5]
        ficha.politicas = _politicas(texto_visivel)
        ficha.avisos_legais = _avisos_legais(texto_visivel)
        ficha.links_funil = _links_funil(html_bruto, resposta.url_final)
        ficha.origem_trafego = _origem_trafego(resposta.url_final, ficha.utms)

        # Plataforma de checkout: pela stack ou pelo link de checkout.
        checkout = next((link for link in ficha.links_funil if link["tipo"] == "checkout"), None)
        if checkout:
            ficha.checkout = checkout["url"]
        elif ficha.stack:
            ficha.checkout = ficha.stack[0]
        else:
            ficha.checkout = ""

        ficha.sinais_escala = _sinais_escala(ficha, texto_visivel)

        # Limitação honesta: pixel de GTM/web pixel pode não estar no HTML.
        if any("Google Tag Manager" in p for p in ficha.pixels) or any("GTM" in t for t in ficha.tags):
            ficha.limitacoes.append(
                "Pixels carregados por GTM ou por web pixel podem não aparecer no HTML: "
                "confirme no Gerenciador de Anúncios."
            )
        if resposta.truncado:
            ficha.limitacoes.append("HTML truncado pelo limite de tamanho: análise parcial.")
        if observacoes:
            ficha.limitacoes.append(f"Observações do dono: {observacoes}")
        if not ficha.links_funil:
            ficha.limitacoes.append("Nenhum link de carrinho/checkout visível no HTML da página inicial.")
        return ficha
