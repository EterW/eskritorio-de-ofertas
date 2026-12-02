"""Sistema de design do Escritório de Ofertas (fonte única da UI).

Toda cor, tamanho de fonte, espaçamento e raio vêm de ``tokens.py``; este
módulo junta os utilitários de desenho (texto, caixa, barra), a paleta da
cena isométrica e as funções históricas ``draw_text``/``draw_panel``/
``wrap_lines`` (antes em ``theme.py``, agora unificadas aqui).

Também guarda o ``Quadro``: o contexto de um frame desenhado. Cada função de
desenho registra nele os textos (para o teste de sobreposição), as áreas
clicáveis e os tooltips (texto completo de itens cortados com reticências).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import pygame

from . import tokens

# ===== Cores (derivadas dos tokens; nomes antigos mantidos para quem usa) =====
Cor = tokens.Cor


def _hex(valor: str) -> Cor:
    return tokens.cor_de_hex(valor)


COR: dict[str, Cor] = {
    **tokens.COR,
    # nomes históricos do painel → tokens
    "superficie": tokens.COR["painel"],
    "elevada": tokens.COR["painel_alto"],
    "texto_2": tokens.COR["texto_suave"],
    "erro": tokens.COR["perigo"],
    "trilha": tokens.TRILHA,
    "hover": tokens.HOVER,
}

# ===== Tipografia =====
TAM_PEQ = tokens.T_LEGENDA
TAM_DADO = tokens.T_CORPO
TAM_SUB = tokens.T_SUB
TAM_TIT = tokens.T_TITULO

_FONTES_WIN = Path("C:/Windows/Fonts")
_FONTE_DADOS = ("segoeui.ttf", "segoeui, arial, sans")
_FONTE_DADOS_BOLD = ("seguisb.ttf", "segoeui, arial, sans")
_FONTE_TITULO = ("consolab.ttf", "consolas, monospace")

# ===== Espaçamento (grade de 4 px) =====
G = tokens.E1
RAIO = tokens.RAIO_P
BORDA = tokens.BORDA

# ===== Layout da janela (canvas base 1280×800, escalado para a janela) =====
LARGURA = 1280
ALTURA = 800
BASE_WIDTH = LARGURA
BASE_HEIGHT = ALTURA
TOPO_H = 44
PAINEL_W = 360
PAINEL_X = LARGURA - PAINEL_W  # 920
MAPA_W = PAINEL_X
ACOES_H = 40
CHAT_H = 140
CHAT_Y = ALTURA - CHAT_H  # 660
# Barra de ferramentas logo abaixo do título (padrão de programa de escritório).
ACOES_Y = TOPO_H  # 44
MAPA_Y = ACOES_Y + ACOES_H  # 84
MAPA_H = CHAT_Y - MAPA_Y  # 576
ABAS_H = 36
PAD = 4 * G  # 16


@lru_cache(maxsize=64)
def _carregar(arquivo: str, fallback: str, tamanho: int) -> pygame.font.Font:
    caminho = _FONTES_WIN / arquivo
    try:
        return pygame.font.Font(str(caminho), tamanho)
    except (OSError, FileNotFoundError):
        return pygame.font.SysFont(fallback, tamanho)


def fonte(tamanho: int = TAM_DADO, *, negrito: bool = False, titulo: bool = False) -> pygame.font.Font:
    familia = _FONTE_TITULO if titulo else (_FONTE_DADOS_BOLD if negrito else _FONTE_DADOS)
    if not pygame.font.get_init():
        pygame.font.init()
    f = _carregar(*familia, tamanho)
    try:
        f.size("")
    except pygame.error:
        # pygame foi encerrado e reiniciado: as fontes em cache morreram.
        _carregar.cache_clear()
        f = _carregar(*familia, tamanho)
    return f


def texto_ajustado(fonte_: pygame.font.Font, texto: str, largura_max: int) -> tuple[str, bool]:
    """Corta ``texto`` com reticências para caber em ``largura_max``.

    Devolve ``(texto_que_cabe, foi_cortado)``. Quem chama registra o tooltip
    com o texto inteiro quando ``foi_cortado`` for verdadeiro.
    """
    if largura_max <= 0:
        return "", bool(texto)
    if fonte_.size(texto)[0] <= largura_max:
        return texto, False
    reticencias = "…"
    lo, hi = 0, len(texto)
    while lo < hi:  # maior prefixo que cabe com as reticências
        meio = (lo + hi + 1) // 2
        if fonte_.size(texto[:meio].rstrip() + reticencias)[0] <= largura_max:
            lo = meio
        else:
            hi = meio - 1
    return texto[:lo].rstrip() + reticencias, True


def quebrar_linhas(fonte_: pygame.font.Font, texto: str, largura: int) -> list[str]:
    linhas: list[str] = []
    for paragrafo in texto.splitlines() or [""]:
        atual = ""
        for palavra in paragrafo.split():
            candidato = f"{atual} {palavra}".strip()
            if fonte_.size(candidato)[0] <= largura or not atual:
                atual = candidato
            else:
                linhas.append(atual)
                atual = palavra
        linhas.append(atual)
    return linhas


def dinheiro(valor: float | None) -> str:
    """R$ no formato brasileiro. ``None`` vira "—" (sem dado, nunca R$ 0,00 inventado)."""
    if valor is None:
        return "—"
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def numero(valor: float | int | None, casas: int = 0) -> str:
    if valor is None:
        return "—"
    texto = f"{valor:,.{casas}f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


# ===== Quadro (contexto do frame) =====

@dataclass(slots=True)
class Clicavel:
    rect: pygame.Rect
    acao: str
    dado: Any = None


@dataclass(slots=True)
class Controle:
    """Componente interativo desenhado no frame (habilitado ou não), para testes e layout."""

    rect: pygame.Rect
    acao: str
    dado: Any
    rotulo: str
    habilitado: bool
    regiao: str


@dataclass
class Quadro:
    """Registro do que foi desenhado neste frame."""

    textos: list[tuple[str, pygame.Rect, str]] = field(default_factory=list)  # (regiao, rect, texto)
    clicaveis: list[Clicavel] = field(default_factory=list)
    tooltips: list[tuple[pygame.Rect, str]] = field(default_factory=list)
    controles: list[Controle] = field(default_factory=list)
    rolaveis: list[tuple[pygame.Rect, str]] = field(default_factory=list)
    regiao: str = ""

    def clicavel(self, rect: pygame.Rect, acao: str, dado: Any = None) -> None:
        self.clicaveis.append(Clicavel(pygame.Rect(rect), acao, dado))

    def controle(self, rect: pygame.Rect, acao: str, dado: Any, rotulo: str, habilitado: bool) -> None:
        """Registra um controle; só os habilitados recebem clique."""
        self.controles.append(Controle(pygame.Rect(rect), acao, dado, rotulo, habilitado, self.regiao))
        if habilitado:
            self.clicavel(rect, acao, dado)

    def rolavel(self, rect: pygame.Rect, ident: str) -> None:
        self.rolaveis.append((pygame.Rect(rect), ident))

    def rolavel_em(self, pos: tuple[int, int]) -> str | None:
        for rect, ident in reversed(self.rolaveis):
            if rect.collidepoint(pos):
                return ident
        return None

    def achar(self, rotulo: str) -> Controle | None:
        """Primeiro controle com esse rótulo (usado pelos testes de clique simulado)."""
        for item in self.controles:
            if item.rotulo == rotulo:
                return item
        return None

    def tooltip(self, rect: pygame.Rect, texto: str) -> None:
        self.tooltips.append((pygame.Rect(rect), texto))

    def clique_em(self, pos: tuple[int, int]) -> Clicavel | None:
        for item in reversed(self.clicaveis):
            if item.rect.collidepoint(pos):
                return item
        return None

    def tooltip_em(self, pos: tuple[int, int]) -> str | None:
        for rect, texto in reversed(self.tooltips):
            if rect.collidepoint(pos):
                return texto
        return None


def texto(
    sup: pygame.Surface,
    q: Quadro | None,
    conteudo: str,
    pos: tuple[int, int],
    *,
    cor: str | Cor = "texto",
    tam: int = TAM_DADO,
    negrito: bool = False,
    titulo: bool = False,
    largura_max: int | None = None,
    alinhar: str = "esq",  # "esq" | "dir" | "centro" (pos x é a borda/centro correspondente)
    tooltip: str | None = None,
) -> pygame.Rect:
    """Desenha uma linha de texto. Se não couber, corta com "…" e registra tooltip."""
    f = fonte(tam, negrito=negrito, titulo=titulo)
    rgb = COR[cor] if isinstance(cor, str) else cor
    exibido, cortado = (conteudo, False) if largura_max is None else texto_ajustado(f, conteudo, largura_max)
    img = f.render(exibido, True, rgb)
    x, y = pos
    if alinhar == "dir":
        x -= img.get_width()
    elif alinhar == "centro":
        x -= img.get_width() // 2
    sup.blit(img, (x, y))
    rect = pygame.Rect(x, y, img.get_width(), img.get_height())
    if q is not None:
        if exibido:
            q.textos.append((q.regiao, rect, exibido))
        if cortado or tooltip:
            q.tooltip(rect, tooltip or conteudo)
    return rect


def caixa(sup: pygame.Surface, rect: pygame.Rect, *, fundo: str = "superficie",
          borda: str | None = "borda", raio: int = RAIO) -> None:
    pygame.draw.rect(sup, COR[fundo], rect, border_radius=raio)
    if borda:
        pygame.draw.rect(sup, COR[borda], rect, width=BORDA, border_radius=raio)


def ponto(sup: pygame.Surface, centro: tuple[int, int], cor: str, raio: int = 4) -> None:
    pygame.draw.circle(sup, COR[cor], centro, raio)


def barra(sup: pygame.Surface, rect: pygame.Rect, valor: float, maximo: float, *,
          cor: str = "destaque", marca: float | None = None) -> None:
    """Barra fina de progresso. ``marca`` desenha um traço (ex.: limiar)."""
    pygame.draw.rect(sup, COR["trilha"], rect, border_radius=rect.height // 2)
    razao = 0.0 if maximo <= 0 else max(0.0, min(1.0, valor / maximo))
    if razao > 0:
        cheio = pygame.Rect(rect.x, rect.y, max(rect.height, int(rect.width * razao)), rect.height)
        pygame.draw.rect(sup, COR[cor], cheio, border_radius=rect.height // 2)
    if marca is not None and maximo > 0:
        mx = rect.x + int(rect.width * max(0.0, min(1.0, marca / maximo)))
        pygame.draw.line(sup, COR["texto_2"], (mx, rect.y - 2), (mx, rect.bottom + 1), 1)


def separador(sup: pygame.Surface, x1: int, x2: int, y: int) -> None:
    pygame.draw.line(sup, COR["borda"], (x1, y), (x2, y), 1)


def com_regiao(q: Quadro | None, regiao: str, desenhar: Callable[[], Any]) -> Any:
    """Executa ``desenhar`` marcando os textos com a região (para o teste de layout)."""
    if q is None:
        return desenhar()
    anterior = q.regiao
    q.regiao = regiao
    try:
        return desenhar()
    finally:
        q.regiao = anterior


# ===== Cena isométrica (paleta de arte, antes em theme.py) =====

COLORS: dict[str, Cor] = {
    **tokens.PALETA_CENA,
    # nomes de UI usados pela cena → tokens
    "bg": tokens.COR["fundo"],
    "panel": tokens.COR["painel"],
    "panel_light": tokens.COR["painel_alto"],
    "line": tokens.COR["borda"],
    "text": tokens.COR["texto"],
    "muted": tokens.COR["texto_suave"],
    "blue": tokens.COR["destaque"],
    "green": tokens.COR["sucesso"],
    "yellow": tokens.COR["alerta"],
    "red": tokens.COR["perigo"],
}


@lru_cache(maxsize=32)
def _fonte_cena(tamanho: int) -> pygame.font.Font:
    return _carregar("consola.ttf", "consolas, monospace", tamanho)


def fonte_cena(tamanho: int) -> pygame.font.Font:
    """Fonte de terminal da cena (visual pixel/retrô). Refaz o cache se o pygame reiniciou."""
    if not pygame.font.get_init():
        pygame.font.init()
    f = _fonte_cena(tamanho)
    try:
        f.size("")
    except pygame.error:
        _carregar.cache_clear()
        _fonte_cena.cache_clear()
        f = _fonte_cena(tamanho)
    return f


def _rgb(cor: str | Cor) -> Cor:
    return COLORS.get(cor, COR.get(cor, tokens.COR["texto"])) if isinstance(cor, str) else cor


def draw_text(
    surface: pygame.Surface,
    text: str,
    position: tuple[int, int],
    *,
    color: str | Cor = "text",
    size: int = TAM_DADO,
    max_width: int | None = None,
    line_height: int | None = None,
) -> int:
    """Desenha texto da cena (quebra linhas se ``max_width``) e devolve a altura usada."""
    f = fonte_cena(size)
    rgb = _rgb(color)
    linhas = [text] if max_width is None else wrap_lines(text, max_width, size)
    altura = line_height or size + G
    for indice, linha in enumerate(linhas):
        surface.blit(f.render(linha, True, rgb), (position[0], position[1] + indice * altura))
    return len(linhas) * altura if len(linhas) > 1 else f.get_height()


def draw_panel(
    surface: pygame.Surface,
    rect: pygame.Rect,
    *,
    fill: str | Cor = "panel",
    border: str | Cor = "line",
    width: int = BORDA,
    radius: int = 0,
) -> None:
    pygame.draw.rect(surface, _rgb(fill), rect, border_radius=radius)
    if width:
        pygame.draw.rect(surface, _rgb(border), rect, width=width, border_radius=radius)


def wrap_lines(text: str, width: int, size: int = TAM_DADO) -> list[str]:
    linhas: list[str] = []
    f = fonte_cena(size)
    for paragrafo in text.splitlines() or [""]:
        palavras = paragrafo.split()
        if not palavras:
            linhas.append("")
            continue
        atual = ""
        for palavra in palavras:
            candidato = f"{atual} {palavra}".strip()
            if f.size(candidato)[0] <= width or not atual:
                atual = candidato
            else:
                linhas.append(atual)
                atual = palavra
        if atual:
            linhas.append(atual)
    return linhas
