"""Cartão: superfície elevada com título opcional e faixa de cor à esquerda."""

from __future__ import annotations

import pygame

from .. import tema, tokens

ALTURA_TITULO = 28


def cartao(
    sup: pygame.Surface,
    q: tema.Quadro | None,
    rect: pygame.Rect,
    titulo: str | None = None,
    *,
    faixa: tokens.Cor | None = None,
    elevado: bool = True,
    selecionado: bool = False,
) -> pygame.Rect:
    """Desenha o cartão e devolve a área interna livre para o conteúdo."""
    fundo = tokens.COR["painel_alto"] if elevado else tokens.COR["painel"]
    borda = tokens.COR["destaque"] if selecionado else tokens.COR["borda"]
    pygame.draw.rect(sup, fundo, rect, border_radius=tokens.RAIO_G)
    pygame.draw.rect(sup, borda, rect, width=tokens.BORDA, border_radius=tokens.RAIO_G)
    if faixa is not None:
        pygame.draw.rect(sup, faixa, pygame.Rect(rect.x, rect.y + tokens.E3, tokens.E1, rect.height - 2 * tokens.E3),
                         border_radius=tokens.E1 // 2)
    interno = rect.inflate(-2 * tokens.E4, -2 * tokens.E3)
    if titulo:
        tema.texto(sup, q, titulo, (interno.x, interno.y), tam=tokens.T_SUB, negrito=True,
                   largura_max=interno.width)
        interno = pygame.Rect(interno.x, interno.y + ALTURA_TITULO, interno.width, interno.height - ALTURA_TITULO)
    return interno
