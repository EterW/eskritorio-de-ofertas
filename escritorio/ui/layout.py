"""Layout responsivo da janela: regiões calculadas a partir do tamanho real.

A interface antiga desenhava numa superfície fixa de 1280×800 e escalava tudo
(em janela pequena, ~78%). Aqui as regiões são recalculadas para o tamanho
da janela: em janela estreita o menu vira só ícones e o painel direito vira
gaveta sobre a área central, em vez de encolher o texto.
"""

from __future__ import annotations

from dataclasses import dataclass

import pygame

from . import tokens

TOPO_H = 48
INFERIOR_H = 28
MENU_W = 208
MENU_W_COMPACTO = 56
DIREITO_W = 360
DIREITO_W_ESTREITO = 320
CHAT_FECHADO_H = 32
CHAT_ABERTO_H = 232
CHAT_ABERTO_H_MIN = 160

LARGURA_MENU_COMPLETO = 1440  # a partir daqui o menu mostra texto
LARGURA_PAINEL_LARGO = 1600
LARGURA_MIN_TRES_COLUNAS = 1280  # abaixo disso o painel direito vira gaveta
ALTURA_CHAT_CHEIO = 720
CENTRO_MIN_H = 240


@dataclass(frozen=True, slots=True)
class Layout:
    janela: pygame.Rect
    topo: pygame.Rect
    menu: pygame.Rect
    centro: pygame.Rect
    direito: pygame.Rect | None
    inferior: pygame.Rect
    chat: pygame.Rect | None
    menu_compacto: bool
    direito_sobreposto: bool


def calcular_layout(
    largura: int,
    altura: int,
    *,
    chat_aberto: bool = False,
    painel_direito: bool = True,
) -> Layout:
    """Divide a janela em regiões que não se sobrepõem."""
    janela = pygame.Rect(0, 0, largura, altura)
    compacto = largura < LARGURA_MENU_COMPLETO
    menu_w = MENU_W_COMPACTO if compacto else MENU_W
    meio_y = TOPO_H
    meio_h = altura - TOPO_H - INFERIOR_H

    topo = pygame.Rect(0, 0, largura, TOPO_H)
    inferior = pygame.Rect(0, altura - INFERIOR_H, largura, INFERIOR_H)
    menu = pygame.Rect(0, meio_y, menu_w, meio_h)

    sobreposto = largura < LARGURA_MIN_TRES_COLUNAS
    direito_w = DIREITO_W if largura >= LARGURA_PAINEL_LARGO else DIREITO_W_ESTREITO
    resto_x = menu_w
    resto_w = largura - menu_w
    direito: pygame.Rect | None = None
    if painel_direito and not sobreposto:
        direito = pygame.Rect(largura - direito_w, meio_y, direito_w, meio_h)
        resto_w -= direito_w

    chat_h = CHAT_FECHADO_H
    if chat_aberto:
        chat_h = CHAT_ABERTO_H if altura >= ALTURA_CHAT_CHEIO else CHAT_ABERTO_H_MIN
        chat_h = min(chat_h, max(CHAT_FECHADO_H, meio_h - CENTRO_MIN_H))
    chat = pygame.Rect(resto_x, meio_y + meio_h - chat_h, resto_w, chat_h)
    centro = pygame.Rect(resto_x, meio_y, resto_w, meio_h - chat_h)

    if painel_direito and sobreposto:
        w = min(direito_w, centro.width - tokens.E5)
        direito = pygame.Rect(centro.right - w, centro.y, w, centro.height)

    return Layout(
        janela=janela,
        topo=topo,
        menu=menu,
        centro=centro,
        direito=direito,
        inferior=inferior,
        chat=chat,
        menu_compacto=compacto,
        direito_sobreposto=bool(painel_direito and sobreposto),
    )


def posicionar_popup(dono: pygame.Rect, tamanho: tuple[int, int], area: pygame.Rect) -> pygame.Rect:
    """Posição de um popup/menu ancorado em ``dono`` sem cobri-lo.

    Tenta abaixo, depois acima, depois à direita e à esquerda; sempre dentro de ``area``.
    """
    w, h = min(tamanho[0], area.width), min(tamanho[1], area.height)
    gap = tokens.E1
    candidatos = [
        pygame.Rect(dono.x, dono.bottom + gap, w, h),
        pygame.Rect(dono.x, dono.y - gap - h, w, h),
        pygame.Rect(dono.right + gap, dono.y, w, h),
        pygame.Rect(dono.x - gap - w, dono.y, w, h),
    ]
    for rect in candidatos:
        ajustado = rect.clamp(area)
        if not ajustado.colliderect(dono):
            return ajustado
    return candidatos[0].clamp(area)


def centralizar(tamanho: tuple[int, int], area: pygame.Rect) -> pygame.Rect:
    w, h = min(tamanho[0], area.width - 2 * tokens.E4), min(tamanho[1], area.height - 2 * tokens.E4)
    rect = pygame.Rect(0, 0, w, h)
    rect.center = area.center
    return rect


def grade(area: pygame.Rect, quantidade: int, *, largura_min: int, altura: int, espaco: int) -> list[pygame.Rect]:
    """Células de uma grade responsiva: quantas colunas couberem com ``largura_min``."""
    colunas = max(1, (area.width + espaco) // (largura_min + espaco))
    largura = (area.width - espaco * (colunas - 1)) // colunas
    celulas: list[pygame.Rect] = []
    for indice in range(quantidade):
        linha, coluna = divmod(indice, colunas)
        celulas.append(
            pygame.Rect(area.x + coluna * (largura + espaco), area.y + linha * (altura + espaco), largura, altura)
        )
    return celulas


def dividir_vertical(area: pygame.Rect, alturas: list[int], espaco: int = tokens.E3) -> list[pygame.Rect]:
    """Empilha blocos de altura fixa; o último bloco com altura 0 ocupa o resto."""
    rects: list[pygame.Rect] = []
    y = area.y
    for indice, h in enumerate(alturas):
        if h <= 0 and indice == len(alturas) - 1:
            h = max(0, area.bottom - y)
        rects.append(pygame.Rect(area.x, y, area.width, h))
        y += h + espaco
    return rects
