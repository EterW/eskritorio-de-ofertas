"""Painel com título: região de tela com cabeçalho e separador."""

from __future__ import annotations

import pygame

from .. import tema, tokens

ALTURA_CABECALHO = 44


def painel(
    sup: pygame.Surface,
    q: tema.Quadro | None,
    rect: pygame.Rect,
    titulo: str,
    *,
    subtitulo: str | None = None,
    borda_esquerda: bool = False,
) -> pygame.Rect:
    """Desenha o fundo, o título e devolve a área de conteúdo (abaixo do cabeçalho)."""
    pygame.draw.rect(sup, tokens.COR["painel"], rect)
    if borda_esquerda:
        pygame.draw.line(sup, tokens.COR["borda"], rect.topleft, rect.bottomleft, tokens.BORDA)
    x = rect.x + tokens.E4
    largura = rect.width - 2 * tokens.E4
    titulo_rect = tema.texto(sup, q, titulo, (x, rect.y + tokens.E3), tam=tokens.T_SUB, negrito=True,
                             largura_max=largura if not subtitulo else largura * 3 // 5)
    if subtitulo:
        tema.texto(sup, q, subtitulo, (x + largura, rect.y + tokens.E3 + tokens.E1), tam=tokens.T_LEGENDA,
                   cor="texto_suave", alinhar="dir", largura_max=largura - titulo_rect.width - tokens.E3)
    y = rect.y + ALTURA_CABECALHO
    pygame.draw.line(sup, tokens.COR["borda"], (rect.x, y - 1), (rect.right, y - 1), tokens.BORDA)
    return pygame.Rect(x, y + tokens.E3, largura, rect.bottom - y - 2 * tokens.E3)
