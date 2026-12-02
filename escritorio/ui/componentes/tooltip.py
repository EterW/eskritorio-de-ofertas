"""Tooltip: caixa com o texto completo perto do mouse, sempre dentro da área."""

from __future__ import annotations

import pygame

from .. import tema, tokens

LARGURA_MAX = 320


def tooltip(sup: pygame.Surface, area: pygame.Rect, pos: tuple[int, int], texto: str) -> pygame.Rect:
    f = tema.fonte(tokens.T_LEGENDA)
    linhas = tema.quebrar_linhas(f, texto, LARGURA_MAX)
    altura_linha = f.get_linesize()
    w = max(f.size(linha)[0] for linha in linhas) + 2 * tokens.E2
    h = altura_linha * len(linhas) + 2 * tokens.E2 - tokens.E1
    rect = pygame.Rect(pos[0] + tokens.E3, pos[1] + tokens.E5, w, h)
    if rect.right > area.right:
        rect.right = pos[0] - tokens.E2
    if rect.bottom > area.bottom:
        rect.bottom = pos[1] - tokens.E2
    rect.clamp_ip(area)
    pygame.draw.rect(sup, tokens.COR["painel_alto"], rect, border_radius=tokens.RAIO_P)
    pygame.draw.rect(sup, tokens.COR["destaque"], rect, width=tokens.BORDA, border_radius=tokens.RAIO_P)
    for i, linha in enumerate(linhas):
        img = f.render(linha, True, tokens.COR["texto"])
        sup.blit(img, (rect.x + tokens.E2, rect.y + tokens.E1 + i * altura_linha))
    return rect
