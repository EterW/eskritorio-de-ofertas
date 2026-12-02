"""Radar de Reclamações — coletor do Reclame Aqui (docs/radar_reclamacoes.md).

Regras que este módulo garante:

* só ``https://www.reclameaqui.com.br/empresa/<slug>/`` e a lista de
  reclamações dela; nunca /busca/, /respondendo/, /confieaqui/, /reclamar/ nem
  a página individual da reclamação (onde está o texto do consumidor);
* robots.txt lido e respeitado; 1 requisição a cada ``intervalo_s``; no máximo
  ``max_paginas`` por plataforma por execução; cache local;
* bloqueio (403, 429, captcha/verificação) → para na hora, sem nova tentativa,
  e a plataforma passa para o modo assistido (página salva pelo dono);
* nada de dado pessoal: o parser só lê título, data, status e link, e o
  título passa por ``remover_dados_pessoais``.

A rede passa pelo ``FetcherSeguro`` (bloqueio de rede interna em cada salto e
na conexão).
"""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

from ..ia.nsi_fetcher import (
    MOTIVO_BLOQUEADO,
    MOTIVO_CAPTCHA,
    MOTIVO_LIMITE,
    MOTIVOS_DE_BLOQUEIO,
    ErroFetcher,
    FetcherSeguro,
    UrlInvalida,
    diagnosticar_resposta,
    mensagem_motivo,
)
from ..ia.privacidade_texto import remover_dados_pessoais
from .radar_analise import Reclamacao, classificar, extrair_produto

logger = logging.getLogger(__name__)

HOST = "www.reclameaqui.com.br"
MOTIVO_CANCELADO = "cancelado pelo dono"
FATIA_ESPERA_S = 0.1  # a espera do ritmo checa o cancelamento a cada fatia
# Texto do motivo de bloqueio no Radar (o da análise de ofertas fala em "observações", que aqui não existem).
BLOQUEIO_RADAR = {
    MOTIVO_CAPTCHA: "o site pediu verificação humana (desafio Cloudflare/captcha); nada foi contornado",
    MOTIVO_BLOQUEADO: "o site recusou o acesso automático; nada foi contornado",
    MOTIVO_LIMITE: "o site pediu para diminuir o ritmo (limite de requisições); o Radar parou aqui",
}
BASE = f"https://{HOST}"
URL_ROBOTS = f"{BASE}/robots.txt"
MODO_AUTOMATICO = "automatico"
MODO_ASSISTIDO = "assistido"
CAMINHOS_PROIBIDOS = ("/busca/", "/respondendo/", "/confieaqui/", "/reclamar/")
_RE_EMPRESA = re.compile(r"^/empresa/(?P<slug>[a-z0-9-]+)/(?:lista-reclamacoes/)?$")
_RE_PAGINA = re.compile(r"^pagina=\d{1,3}$")
# Link de uma reclamação: /<slug-da-empresa>/<titulo>_<id>/ (relativo ou absoluto).
_RE_LINK_RECLAMACAO = re.compile(
    r"<a\b[^>]*href=\"(?P<href>(?:https://www\.reclameaqui\.com\.br)?/(?P<emp>[a-z0-9-]+)/[a-z0-9-]+_[A-Za-z0-9-]+/?)\""
    r"[^>]*>(?P<titulo>.*?)</a>", re.S | re.I)
_RE_CANONICO = re.compile(r"<link[^>]+rel=\"canonical\"[^>]+href=\"[^\"]*/empresa/(?P<slug>[a-z0-9-]+)/", re.I)
_RE_H1 = re.compile(r"<h1[^>]*>(?P<nome>.*?)</h1>", re.S | re.I)
_RE_DATA_ISO = re.compile(r"datetime=\"(\d{4}-\d{2}-\d{2})")
_RE_DATA_BR = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")
_RE_HA_DIAS = re.compile(r"(?i)h[áa]\s+(\d+)\s+dias?")
_RE_HA_HORAS = re.compile(r"(?i)h[áa]\s+\d+\s+(?:horas?|minutos?)")
_RE_PROXIMA = re.compile(r"href=\"(?P<href>/empresa/[a-z0-9-]+/lista-reclamacoes/\?pagina=\d{1,3})\"")
_RE_TAG = re.compile(r"<[^>]+>")
STATUS_CONHECIDOS = ("Não respondida", "Respondida", "Resolvido", "Não resolvido", "Em réplica")
JANELA_APOS_LINK = 700  # caracteres depois do link onde ficam data e status do mesmo cartão
CACHE_VALIDADE_S = 6 * 3600


def url_permitida(url: str) -> bool:
    """Só páginas públicas de empresa no Reclame Aqui (https), com paginação opcional."""
    partes = urlsplit(url)
    if partes.scheme != "https" or partes.hostname != HOST:
        return False
    if any(partes.path.startswith(p) for p in CAMINHOS_PROIBIDOS):
        return False
    if partes.query and not _RE_PAGINA.fullmatch(partes.query):
        return False
    return bool(_RE_EMPRESA.fullmatch(partes.path))


def url_empresa(slug: str) -> str:
    return f"{BASE}/empresa/{slug}/"


def url_lista(slug: str) -> str:
    return f"{BASE}/empresa/{slug}/lista-reclamacoes/"


class RegrasRobots:
    """robots.txt do site (stdlib ``urllib.robotparser``, sem rede própria)."""

    def __init__(self, parser: RobotFileParser | None) -> None:
        self._parser = parser

    @classmethod
    def de_texto(cls, texto: str) -> RegrasRobots:
        parser = RobotFileParser()
        parser.parse(texto.splitlines())
        return cls(parser)

    def permite(self, url: str, agente: str = "*") -> bool:
        return self._parser is None or self._parser.can_fetch(agente, url)


@dataclass(slots=True, frozen=True)
class Plataforma:
    chave: str
    nome: str
    slug: str
    ativo: bool = True
    confirmado: bool = False
    modo: str = MODO_ASSISTIDO
    motivo: str = ""


@dataclass(slots=True, frozen=True)
class ConfigRadar:
    automatica: bool = False
    janela_dias: int = 3
    intervalo_s: float = 3.0
    max_paginas: int = 10
    timeout_s: float = 20.0
    user_agent: str = "apex-zero-radar/1.0 (+agente local de pesquisa; respeita robots.txt)"

    @classmethod
    def de_dict(cls, dados: dict[str, Any]) -> ConfigRadar:
        campos = {k: v for k, v in dados.items() if k in cls.__dataclass_fields__}
        return cls(**campos)


def plataformas_da_config(dados: dict[str, Any]) -> list[Plataforma]:
    plataformas: list[Plataforma] = []
    for chave, bloco in dados.items():
        if not chave.startswith("plataforma_") or not isinstance(bloco, dict):
            continue
        plataformas.append(Plataforma(
            chave=chave.removeprefix("plataforma_"), nome=str(bloco.get("nome", chave)),
            slug=str(bloco.get("slug", "")), ativo=bool(bloco.get("ativo", False)),
            confirmado=bool(bloco.get("confirmado", False)), modo=str(bloco.get("modo", MODO_ASSISTIDO)),
            motivo=str(bloco.get("motivo", "")),
        ))
    return plataformas


@dataclass(slots=True)
class ResultadoPlataforma:
    plataforma: Plataforma
    reclamacoes: list[Reclamacao] = field(default_factory=list)
    confirmado: bool = False
    bloqueado: bool = False
    modo: str = MODO_AUTOMATICO
    motivo: str = ""
    paginas_lidas: int = 0


# ----------------------------------------------------------------- parser


def _texto_limpo(fragmento: str) -> str:
    return " ".join(html_lib.unescape(_RE_TAG.sub(" ", fragmento)).split())


def _data(trecho: str, hoje: date) -> date | None:
    if (m := _RE_DATA_ISO.search(trecho)) is not None:
        return date.fromisoformat(m.group(1))
    if (m := _RE_DATA_BR.search(trecho)) is not None:
        try:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    if (m := _RE_HA_DIAS.search(trecho)) is not None:
        return hoje - timedelta(days=int(m.group(1)))
    if _RE_HA_HORAS.search(trecho):
        return hoje
    return None


def _status(trecho: str) -> str:
    texto = _texto_limpo(trecho)
    return next((s for s in STATUS_CONHECIDOS if s in texto), "")


def extrair_reclamacoes(html: str, plataforma: str, *, hoje: date, janela_dias: int,
                        desempate: Callable[[str], str] | None = None) -> list[Reclamacao]:
    """Reclamações da lista (título, data, status, link) dentro da janela; nada do consumidor."""
    reclamacoes: list[Reclamacao] = []
    vistos: set[str] = set()
    limite = hoje - timedelta(days=janela_dias - 1)
    for m in _RE_LINK_RECLAMACAO.finditer(html):
        href = m.group("href")
        link = href if href.startswith("http") else f"{BASE}{href}"
        if link in vistos or m.group("emp") in ("empresa", "busca", "reclamar", "respondendo", "confieaqui"):
            continue
        titulo = remover_dados_pessoais(_texto_limpo(m.group("titulo")))
        if not titulo:
            continue
        depois = html[m.end(): m.end() + JANELA_APOS_LINK]
        proximo = _RE_LINK_RECLAMACAO.search(depois)
        cartao = depois[: proximo.start()] if proximo else depois
        quando = _data(cartao, hoje)
        if quando is None or not limite <= quando <= hoje:
            continue
        vistos.add(link)
        reclamacoes.append(Reclamacao(
            plataforma=plataforma, titulo=titulo, produto=extrair_produto(titulo, plataforma, desempate),
            categoria=classificar(titulo), data=quando, status=_status(cartao), link=link,
        ))
    return reclamacoes


def slug_da_pagina(html: str) -> str | None:
    m = _RE_CANONICO.search(html)
    return m.group("slug") if m else None


# ----------------------------------------------------------------- coletor


class ColetorRadar:
    """Lê as páginas de empresa de uma plataforma, no ritmo e sem contornar bloqueio."""

    def __init__(self, fetcher: FetcherSeguro, config: ConfigRadar, *, pasta_cache: Path,
                 relogio: Callable[[], float] = time.monotonic, dormir: Callable[[float], None] = time.sleep,
                 hoje: Callable[[], date] = date.today, cancelado: Callable[[], bool] = lambda: False,
                 desempate: Callable[[str], str] | None = None) -> None:
        self.fetcher = fetcher
        self.config = config
        self.pasta_cache = Path(pasta_cache)
        self._relogio = relogio
        self._dormir = dormir
        self._hoje = hoje
        self._cancelado = cancelado
        self._desempate = desempate
        self._ultima: float | None = None
        self._robots: RegrasRobots | None = None

    # -------------------------------------------------------------- rede

    def _esperar_vez(self) -> None:
        """Respeita o ritmo em fatias curtas: cancelar (ou fechar o app) interrompe a espera na hora."""
        if self._ultima is not None:
            fim = self._ultima + self.config.intervalo_s
            while (falta := fim - self._relogio()) > 0 and not self._cancelado():
                self._dormir(min(falta, FATIA_ESPERA_S))
        self._ultima = self._relogio()

    def _cache(self, url: str) -> Path:
        return self.pasta_cache / f"{hashlib.sha256(url.encode()).hexdigest()[:24]}.json"

    def _ler_cache(self, url: str) -> str | None:
        caminho = self._cache(url)
        try:
            dados = json.loads(caminho.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if time.time() - float(dados.get("quando", 0)) > CACHE_VALIDADE_S:
            return None
        return str(dados.get("html", ""))

    def _gravar_cache(self, url: str, html: str) -> None:
        try:
            self.pasta_cache.mkdir(parents=True, exist_ok=True)
            self._cache(url).write_text(json.dumps({"quando": time.time(), "html": html}), encoding="utf-8")
        except OSError:
            logger.warning("Não consegui gravar o cache do Radar em %s", self.pasta_cache)

    def _robots_txt(self) -> RegrasRobots:
        if self._robots is None:
            self._esperar_vez()
            try:
                resposta = self.fetcher.buscar(URL_ROBOTS)
                texto = resposta.texto if resposta.ok else ""
            except (ErroFetcher, UrlInvalida) as exc:
                logger.warning("robots.txt indisponível: %s", exc)
                texto = ""
            # Sem robots.txt legível o Radar não segue: regra mais restritiva possível.
            self._robots = RegrasRobots.de_texto(texto or "User-agent: *\nDisallow: /")
        return self._robots

    def _buscar(self, url: str) -> tuple[str | None, str]:
        """HTML da página ou (None, motivo). Motivo vazio = sucesso."""
        if not url_permitida(url):
            return None, f"endereço fora das regras do Radar: {url}"
        if not self._robots_txt().permite(url):
            return None, f"robots.txt não permite {urlsplit(url).path}"
        if (guardado := self._ler_cache(url)) is not None:
            return guardado, ""
        self._esperar_vez()
        if self._cancelado():
            return None, MOTIVO_CANCELADO
        try:
            resposta = self.fetcher.buscar(url)
        except (ErroFetcher, UrlInvalida) as exc:
            motivo = getattr(exc, "motivo", "")
            return None, (f"bloqueio: {exc}" if motivo in MOTIVOS_DE_BLOQUEIO else str(exc))
        diagnostico = diagnosticar_resposta(resposta.status, resposta.texto)
        if diagnostico is not None:
            if diagnostico in MOTIVOS_DE_BLOQUEIO:
                return None, f"bloqueio: {BLOQUEIO_RADAR.get(diagnostico, diagnostico)} (HTTP {resposta.status})"
            return None, mensagem_motivo(diagnostico, resposta.status)
        self._gravar_cache(url, resposta.texto)
        return resposta.texto, ""

    # -------------------------------------------------------------- coleta

    def coletar(self, plataforma: Plataforma) -> ResultadoPlataforma:
        resultado = ResultadoPlataforma(plataforma)
        if not self.config.automatica:
            resultado.modo = MODO_ASSISTIDO
            resultado.motivo = "coleta automática desligada: use Importar página salva"
            return resultado
        html, motivo = self._buscar(url_empresa(plataforma.slug))
        if html is None:
            return self._falha(resultado, motivo)
        resultado.paginas_lidas = 1
        resultado.confirmado = slug_da_pagina(html) == plataforma.slug and _RE_H1.search(html) is not None
        if not resultado.confirmado:
            resultado.motivo = f"a página /empresa/{plataforma.slug}/ não confirma a empresa (slug errado?)"
            return resultado
        url = url_lista(plataforma.slug)
        while url and resultado.paginas_lidas < self.config.max_paginas and not self._cancelado():
            html, motivo = self._buscar(url)
            if html is None:
                return self._falha(resultado, motivo)
            resultado.paginas_lidas += 1
            novas = extrair_reclamacoes(html, plataforma.nome, hoje=self._hoje(),
                                        janela_dias=self.config.janela_dias, desempate=self._desempate)
            resultado.reclamacoes.extend(novas)
            proxima = _RE_PROXIMA.search(html)
            url = f"{BASE}{proxima.group('href')}" if proxima and novas else ""
        return resultado

    @staticmethod
    def _falha(resultado: ResultadoPlataforma, motivo: str) -> ResultadoPlataforma:
        resultado.motivo = motivo
        if motivo.startswith("bloqueio"):
            # Nunca contornar: registra, avisa e passa a plataforma para o modo assistido.
            resultado.bloqueado = True
            resultado.modo = MODO_ASSISTIDO
        return resultado


# ----------------------------------------------------------------- modo assistido


@dataclass(slots=True)
class PaginaImportada:
    arquivo: Path
    plataforma: Plataforma | None
    reclamacoes: list[Reclamacao] = field(default_factory=list)
    erro: str = ""


def importar_pagina_salva(arquivo: Path, plataformas: list[Plataforma], *, hoje: date, janela_dias: int,
                          desempate: Callable[[str], str] | None = None) -> PaginaImportada:
    """Lê uma página do Reclame Aqui salva pelo dono no navegador (Ctrl+S) e extrai as reclamações."""
    try:
        html = Path(arquivo).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return PaginaImportada(Path(arquivo), None, erro=f"Não consegui ler o arquivo: {exc}")
    if diagnosticar_resposta(200, html) is not None:
        return PaginaImportada(Path(arquivo), None, erro=(
            "A página salva é a tela de verificação do site, não a lista de reclamações. "
            "Abra a lista no navegador, espere carregar e salve de novo."))
    slug = slug_da_pagina(html)
    nome_arquivo = Path(arquivo).stem.lower()
    plataforma = next((p for p in plataformas if p.slug == slug), None) or next(
        (p for p in plataformas if p.slug and p.slug in nome_arquivo), None)
    if plataforma is None:
        return PaginaImportada(Path(arquivo), None, erro=(
            f"Não reconheci a empresa da página (slug {slug or 'ausente'}). "
            "Cadastre a plataforma em Configurar plataformas ou salve a página /empresa/<slug>/lista-reclamacoes/."))
    reclamacoes = extrair_reclamacoes(html, plataforma.nome, hoje=hoje, janela_dias=janela_dias,
                                      desempate=desempate)
    return PaginaImportada(Path(arquivo), plataforma, reclamacoes)
