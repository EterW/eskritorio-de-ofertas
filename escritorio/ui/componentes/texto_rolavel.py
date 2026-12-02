"""Visualizador de texto rolável (Markdown simples: títulos, listas e tabelas).

A quebra de linhas é cacheada por (texto, largura) dentro do estado, para não
refazer o layout a cada frame. A roda do mouse rola (o app chama ``rolar``).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pygame

from .. import tema, tokens

ESPESSURA_BARRA = 6
PASSO_ROLAGEM = 48


@dataclass(slots=True)
class LinhaRender:
    texto: str
    tam: int
    negrito: bool
    cor: str
    recuo: int
    mono: bool


@dataclass(slots=True)
class EstadoRolagem:
    deslocamento: int = 0
    altura_total: int = 0
    altura_visivel: int = 0
    _chave: tuple[int, int, bool] | None = None
    _linhas: list[LinhaRender] = field(default_factory=list)

    def rolar(self, passos: int) -> None:
        self.deslocamento -= passos * PASSO_ROLAGEM
        self.limitar()

    def limitar(self) -> None:
        maximo = max(0, self.altura_total - self.altura_visivel)
        self.deslocamento = max(0, min(maximo, self.deslocamento))

    def ao_topo(self) -> None:
        self.deslocamento = 0


def _classificar(linha: str, mono: bool) -> tuple[str, int, bool, str, int, bool]:
    """(texto, tamanho, negrito, cor, recuo, monoespaçado) de uma linha Markdown."""
    if mono:
        return linha, tokens.T_LEGENDA, False, "texto", 0, True
    s = linha.rstrip()
    if s.startswith("# "):
        return s[2:], tokens.T_TITULO, True, "texto", 0, False
    if s.startswith("## "):
        return s[3:], tokens.T_SUB, True, "texto", 0, False
    if s.startswith("### "):
        return s[4:], tokens.T_CORPO, True, "texto", 0, False
    if s.startswith(("- ", "* ")):
        return "• " + s[2:], tokens.T_CORPO, False, "texto", tokens.E3, False
    if s.startswith("|"):
        if set(s.replace("|", "").strip()) <= {"-", ":", " "}:
            return "", tokens.T_LEGENDA, False, "texto_suave", 0, True
        celulas = [c.strip() for c in s.strip("|").split("|")]
        return "  ·  ".join(celulas), tokens.T_LEGENDA, False, "texto", tokens.E2, False
    if s.startswith(">"):
        return s.lstrip("> "), tokens.T_CORPO, False, "texto_suave", tokens.E3, False
    return s.replace("**", ""), tokens.T_CORPO, False, "texto_suave", 0, False


def _fonte(tam: int, negrito: bool, mono: bool) -> pygame.font.Font:
    return tema.fonte_cena(tam) if mono else tema.fonte(tam, negrito=negrito)


def preparar(texto: str, largura: int, estado: EstadoRolagem, monoespacado: bool = False) -> list[LinhaRender]:
    chave = (hash(texto), largura, monoespacado)
    if estado._chave == chave:
        return estado._linhas
    linhas: list[LinhaRender] = []
    for bruta in texto.splitlines() or [""]:
        conteudo, tam, negrito, cor, recuo, mono = _classificar(bruta, monoespacado)
        f = _fonte(tam, negrito, mono)
        for parte in tema.quebrar_linhas(f, conteudo, max(10, largura - recuo - ESPESSURA_BARRA - tokens.E2)):
            linhas.append(LinhaRender(parte, tam, negrito, cor, recuo, mono))
    estado._chave, estado._linhas = chave, linhas
    estado.altura_total = sum(_fonte(item.tam, item.negrito, item.mono).get_linesize() for item in linhas)
    return linhas


def texto_rolavel(
    sup: pygame.Surface,
    q: tema.Quadro | None,
    rect: pygame.Rect,
    texto: str,
    estado: EstadoRolagem,
    ident: str,
    *,
    monoespacado: bool = False,
) -> None:
    linhas = preparar(texto, rect.width, estado, monoespacado)
    estado.altura_visivel = rect.height
    estado.limitar()
    if q is not None:
        q.rolavel(rect, ident)
    anterior = sup.get_clip()
    sup.set_clip(rect.clip(anterior) if anterior else rect)
    y = rect.y - estado.deslocamento
    for item in linhas:
        f = _fonte(item.tam, item.negrito, item.mono)
        altura = f.get_linesize()
        if y + altura >= rect.y and y <= rect.bottom and item.texto:
            sup.blit(f.render(item.texto, True, tema.COR[item.cor]), (rect.x + item.recuo, y))
        y += altura
    sup.set_clip(anterior)
    if estado.altura_total > rect.height:
        trilho = pygame.Rect(rect.right - ESPESSURA_BARRA, rect.y, ESPESSURA_BARRA, rect.height)
        pygame.draw.rect(sup, tokens.TRILHA, trilho, border_radius=ESPESSURA_BARRA // 2)
        prop = rect.height / estado.altura_total
        h = max(tokens.E5, int(rect.height * prop))
        maximo = max(1, estado.altura_total - rect.height)
        yb = rect.y + int((rect.height - h) * estado.deslocamento / maximo)
        pygame.draw.rect(sup, tokens.COR["texto_suave"], pygame.Rect(trilho.x, yb, ESPESSURA_BARRA, h),
                         border_radius=ESPESSURA_BARRA // 2)
