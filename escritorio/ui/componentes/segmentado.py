"""Controle segmentado (ex.: Nível 1 | 2 | 3) e interruptor liga/desliga."""

from __future__ import annotations

from typing import Any

import pygame

from .. import tema, tokens
from .base import EstadoVisual, Interacao, anel_foco

LARGURA_INTERRUPTOR = 40
ALTURA_INTERRUPTOR = 22


def segmentado(
    sup: pygame.Surface,
    q: tema.Quadro | None,
    ui: Interacao,
    rect: pygame.Rect,
    opcoes: list[tuple[Any, str]],
    selecionado: Any,
    acao: str,
    *,
    desabilitado: bool = False,
) -> None:
    """Desenha os segmentos; clicar registra ``acao`` com o valor do segmento."""
    pygame.draw.rect(sup, tokens.COR["fundo"], rect, border_radius=tokens.RAIO_P)
    pygame.draw.rect(sup, tokens.COR["borda"], rect, width=tokens.BORDA, border_radius=tokens.RAIO_P)
    largura = rect.width // max(1, len(opcoes))
    for i, (valor, rotulo) in enumerate(opcoes):
        seg = pygame.Rect(rect.x + i * largura, rect.y, largura if i < len(opcoes) - 1 else rect.right - (rect.x + i * largura),
                          rect.height)
        ident = f"seg:{acao}:{valor}"
        estado = ui.estado(ident, seg, desabilitado)
        ativo = valor == selecionado
        interno = seg.inflate(-tokens.E1, -tokens.E1)
        if ativo:
            cor = tokens.FUNDO_DESABILITADO if desabilitado else tokens.COR["destaque"]
            pygame.draw.rect(sup, cor, interno, border_radius=tokens.RAIO_P - 2)
        elif estado in (EstadoVisual.HOVER, EstadoVisual.PRESSIONADO):
            pygame.draw.rect(sup, tokens.HOVER, interno, border_radius=tokens.RAIO_P - 2)
        if estado is EstadoVisual.FOCO:
            anel_foco(sup, seg)
        if desabilitado:
            cor_texto: tokens.Cor | str = tokens.TEXTO_DESABILITADO
        else:
            cor_texto = tokens.COR["fundo"] if ativo else tokens.COR["texto"]
        f = tema.fonte(tokens.T_CORPO, negrito=True)
        tema.texto(sup, q, rotulo, (seg.centerx, seg.centery - f.get_height() // 2), cor=cor_texto,
                   tam=tokens.T_CORPO, negrito=True, alinhar="centro", largura_max=seg.width - tokens.E2)
        if q is not None:
            q.controle(seg, acao, valor, rotulo, not desabilitado)


def interruptor(
    sup: pygame.Surface,
    q: tema.Quadro | None,
    ui: Interacao,
    pos: tuple[int, int],
    ligado: bool,
    rotulo: str,
    acao: str,
    dado: Any = None,
    *,
    largura_rotulo: int = 260,
    desabilitado: bool = False,
) -> pygame.Rect:
    """Interruptor com rótulo à esquerda. Devolve a área clicável inteira."""
    f = tema.fonte(tokens.T_CORPO)
    area = pygame.Rect(pos[0], pos[1], largura_rotulo + tokens.E3 + LARGURA_INTERRUPTOR, ALTURA_INTERRUPTOR)
    tema.texto(sup, q, rotulo, (area.x, area.centery - f.get_height() // 2),
               cor="texto_suave" if desabilitado else "texto", largura_max=largura_rotulo)
    trilho = pygame.Rect(area.right - LARGURA_INTERRUPTOR, area.y, LARGURA_INTERRUPTOR, ALTURA_INTERRUPTOR)
    estado = ui.estado(f"int:{acao}:{dado}", area, desabilitado)
    if desabilitado:
        cor = tokens.FUNDO_DESABILITADO
    else:
        cor = tokens.COR["sucesso"] if ligado else tokens.TRILHA
    pygame.draw.rect(sup, cor, trilho, border_radius=ALTURA_INTERRUPTOR // 2)
    if estado is EstadoVisual.HOVER:
        pygame.draw.rect(sup, tokens.COR["destaque"], trilho, width=tokens.BORDA, border_radius=ALTURA_INTERRUPTOR // 2)
    if estado is EstadoVisual.FOCO:
        anel_foco(sup, trilho, ALTURA_INTERRUPTOR // 2)
    raio = ALTURA_INTERRUPTOR // 2 - 3
    cx = trilho.right - raio - 3 if ligado else trilho.x + raio + 3
    pygame.draw.circle(sup, tokens.COR["texto"], (cx, trilho.centery), raio)
    if q is not None:
        q.controle(area, acao, dado, rotulo, not desabilitado)
    return area
