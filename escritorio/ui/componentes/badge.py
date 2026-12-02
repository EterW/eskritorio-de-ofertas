"""Badge de status: cápsula com texto colorido sobre fundo do tom."""

from __future__ import annotations

import pygame

from .. import tema, tokens
from .base import cor_tom

ALTURA = 22


def largura_badge(texto: str) -> int:
    return tema.fonte(tokens.T_LEGENDA, negrito=True).size(texto)[0] + 2 * tokens.E3


def badge(
    sup: pygame.Surface,
    q: tema.Quadro | None,
    pos: tuple[int, int],
    texto: str,
    tom: str = "neutro",
    *,
    alinhar_dir: bool = False,
    solido: bool = False,
) -> pygame.Rect:
    cor = cor_tom(tom)
    w = largura_badge(texto)
    x = pos[0] - w if alinhar_dir else pos[0]
    rect = pygame.Rect(x, pos[1], w, ALTURA)
    fundo = cor if solido else tokens.misturar(tokens.COR["painel"], cor, 0.22)
    pygame.draw.rect(sup, fundo, rect, border_radius=ALTURA // 2)
    pygame.draw.rect(sup, cor, rect, width=tokens.BORDA, border_radius=ALTURA // 2)
    cor_texto = tokens.COR["fundo"] if solido else tokens.misturar(cor, tokens.COR["texto"], 0.35)
    f = tema.fonte(tokens.T_LEGENDA, negrito=True)
    tema.texto(sup, q, texto, (rect.centerx, rect.centery - f.get_height() // 2), cor=cor_texto,
               tam=tokens.T_LEGENDA, negrito=True, alinhar="centro")
    return rect
