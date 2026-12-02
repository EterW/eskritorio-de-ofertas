"""Botão: primário, secundário, perigo, fantasma e ícone.

Estados: normal, hover (transição animada), pressionado, foco e desabilitado.
Botão desabilitado é desenhado mas não registra clique. Botão de ícone sempre
tem tooltip.
"""

from __future__ import annotations

from typing import Any

import pygame

from .. import tema, tokens
from .base import EstadoVisual, Interacao, anel_foco
from .icones import icone

VARIANTES = ("primario", "secundario", "perigo", "fantasma", "icone")
TAM_ICONE = 16


def _cores(variante: str, estado: EstadoVisual, hover: float) -> tuple[tokens.Cor, tokens.Cor, tokens.Cor]:
    """(fundo, borda, texto) para a variante e o estado."""
    c = tokens.COR
    if estado is EstadoVisual.DESABILITADO:
        return tokens.FUNDO_DESABILITADO, c["borda"], tokens.TEXTO_DESABILITADO
    pressionado = estado is EstadoVisual.PRESSIONADO
    if variante == "primario":
        base = c["destaque"]
        fundo = tokens.misturar(base, tokens.misturar(base, c["texto"], 0.18), hover)
        if pressionado:
            fundo = tokens.misturar(base, c["fundo"], 0.2)
        return fundo, fundo, c["fundo"]
    if variante == "perigo":
        base = c["perigo"]
        fundo = tokens.misturar(c["painel_alto"], tokens.misturar(c["painel_alto"], base, 0.35), hover)
        if pressionado:
            fundo = tokens.misturar(c["painel_alto"], base, 0.5)
        return fundo, base, c["texto"]
    if variante in ("fantasma", "icone"):
        fundo = tokens.PRESSIONADO if pressionado else tokens.misturar(c["painel"], tokens.HOVER, hover)
        borda = c["borda"] if pressionado or hover >= 0.5 else fundo
        return fundo, borda, c["texto"] if hover > 0 or pressionado else c["texto_suave"]
    fundo = tokens.PRESSIONADO if pressionado else tokens.misturar(c["painel_alto"], tokens.HOVER, hover)
    borda = tokens.misturar(c["borda"], c["destaque"], hover * 0.6)
    return fundo, borda, c["texto"]


def largura_botao(rotulo: str, *, icone_nome: str | None = None) -> int:
    largura = tema.fonte(tokens.T_CORPO, negrito=True).size(rotulo)[0] + 2 * tokens.E4
    if icone_nome:
        largura += TAM_ICONE + tokens.E2
    return largura


def botao(
    sup: pygame.Surface,
    q: tema.Quadro | None,
    ui: Interacao,
    rect: pygame.Rect,
    rotulo: str,
    acao: str,
    dado: Any = None,
    *,
    variante: str = "secundario",
    icone_nome: str | None = None,
    desabilitado: bool = False,
    tooltip: str | None = None,
    ident: str | None = None,
    ativo: bool = False,
    nome: str | None = None,
) -> pygame.Rect:
    """Desenha um botão e registra o clique (se habilitado). ``ativo`` = alternado/selecionado.

    ``nome`` é o nome completo do controle quando ``rotulo`` é a forma curta
    (janela estreita): vira o tooltip e o rótulo registrado para testes.
    """
    nome = nome or rotulo
    if nome != rotulo and tooltip is None:
        tooltip = nome
    if variante not in VARIANTES:
        raise ValueError(f"Variante de botão desconhecida: {variante}")
    if variante == "icone" and not icone_nome:
        raise ValueError("Botão de ícone precisa de icone_nome.")
    ident = ident or f"botao:{acao}:{dado}:{nome}"
    estado = ui.estado(ident, rect, desabilitado)
    hover = 1.0 if estado is EstadoVisual.PRESSIONADO else ui.progresso_hover(ident)
    fundo, borda, cor_texto = _cores(variante, estado, hover)
    if ativo and estado is not EstadoVisual.DESABILITADO:
        fundo = tokens.misturar(tokens.COR["painel_alto"], tokens.COR["destaque"], 0.25)
        borda, cor_texto = tokens.COR["destaque"], tokens.COR["texto"]
    pygame.draw.rect(sup, fundo, rect, border_radius=tokens.RAIO_P)
    pygame.draw.rect(sup, borda, rect, width=tokens.BORDA, border_radius=tokens.RAIO_P)
    if estado is EstadoVisual.FOCO:
        anel_foco(sup, rect)

    if variante == "icone":
        area = pygame.Rect(0, 0, TAM_ICONE, TAM_ICONE)
        area.center = rect.center
        icone(sup, str(icone_nome), area, cor_texto)
        if q is not None:
            q.tooltip(rect, tooltip or rotulo)
    else:
        _rotulo(sup, q, rect, rotulo, cor_texto, icone_nome, tooltip)
    if q is not None:
        q.controle(rect, acao, dado, nome, not desabilitado)
    return rect


def _rotulo(sup: pygame.Surface, q: tema.Quadro | None, rect: pygame.Rect, rotulo: str, cor: tokens.Cor,
            icone_nome: str | None, tooltip: str | None) -> None:
    f = tema.fonte(tokens.T_CORPO, negrito=True)
    extra = TAM_ICONE + tokens.E2 if icone_nome else 0
    exibido, cortado = tema.texto_ajustado(f, rotulo, rect.width - 2 * tokens.E3 - extra)
    img = f.render(exibido, True, cor)
    x = rect.centerx - (img.get_width() + extra) // 2
    if icone_nome:
        icone(sup, icone_nome, pygame.Rect(x, rect.centery - TAM_ICONE // 2, TAM_ICONE, TAM_ICONE), cor)
        x += extra
    pos = (x, rect.centery - img.get_height() // 2)
    sup.blit(img, pos)
    if q is not None:
        if exibido:
            q.textos.append((q.regiao, pygame.Rect(pos, img.get_size()), exibido))
        if cortado or tooltip:
            q.tooltip(rect, tooltip or rotulo)
