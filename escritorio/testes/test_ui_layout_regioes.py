"""Layout responsivo: regiões dentro da janela e sem sobreposição."""

from __future__ import annotations

import itertools

import pygame
import pytest

from escritorio.ui import layout

RESOLUCOES = [(1280, 720), (1600, 900), (1920, 1080)]


def _regioes(lay: layout.Layout) -> dict[str, pygame.Rect]:
    regioes = {"topo": lay.topo, "menu": lay.menu, "centro": lay.centro, "inferior": lay.inferior}
    if lay.direito is not None and not lay.direito_sobreposto:
        regioes["direito"] = lay.direito
    if lay.chat is not None:
        regioes["chat"] = lay.chat
    return regioes


@pytest.mark.parametrize("tamanho", RESOLUCOES + [(1000, 620)])
@pytest.mark.parametrize("chat_aberto", [False, True])
def test_regioes_dentro_e_sem_sobrepor(tamanho: tuple[int, int], chat_aberto: bool) -> None:
    lay = layout.calcular_layout(*tamanho, chat_aberto=chat_aberto, painel_direito=True)
    janela = pygame.Rect(0, 0, *tamanho)
    regioes = _regioes(lay)
    for nome, rect in regioes.items():
        assert janela.contains(rect), (nome, rect)
        assert rect.width > 0 and rect.height > 0, nome
    for (a, ra), (b, rb) in itertools.combinations(regioes.items(), 2):
        assert not ra.colliderect(rb), (a, b, ra, rb)


@pytest.mark.parametrize("tamanho", RESOLUCOES)
def test_regioes_cobrem_a_janela(tamanho: tuple[int, int]) -> None:
    lay = layout.calcular_layout(*tamanho, chat_aberto=True, painel_direito=True)
    area = sum(r.width * r.height for r in _regioes(lay).values())
    assert area == tamanho[0] * tamanho[1]


def test_menu_compacto_em_janela_estreita() -> None:
    assert layout.calcular_layout(1280, 720).menu_compacto is True
    assert layout.calcular_layout(1920, 1080).menu_compacto is False


def test_janela_pequena_reorganiza_em_vez_de_encolher() -> None:
    lay = layout.calcular_layout(1000, 620, painel_direito=True)
    # O painel direito vira gaveta sobre a área central; a área central não encolhe para caber 3 colunas.
    assert lay.direito_sobreposto is True
    assert lay.direito is not None and lay.centro.contains(lay.direito)
    assert lay.centro.width >= 1000 - layout.MENU_W_COMPACTO


def test_sem_painel_direito_o_centro_ocupa_o_espaco() -> None:
    com = layout.calcular_layout(1600, 900, painel_direito=True)
    sem = layout.calcular_layout(1600, 900, painel_direito=False)
    assert sem.direito is None
    assert sem.centro.width == com.centro.width + com.direito.width


def test_overlay_ancorado_nao_cobre_o_dono() -> None:
    area = pygame.Rect(0, 0, 1280, 720)
    dono = pygame.Rect(600, 40, 200, 32)
    pop = layout.posicionar_popup(dono, (240, 120), area)
    assert area.contains(pop)
    assert not pop.colliderect(dono)
    # Encostado no fundo: abre para cima, ainda sem cobrir o dono.
    dono_baixo = pygame.Rect(600, 690, 200, 24)
    pop2 = layout.posicionar_popup(dono_baixo, (240, 120), area)
    assert area.contains(pop2) and not pop2.colliderect(dono_baixo)


def test_layout_de_grade() -> None:
    celulas = layout.grade(pygame.Rect(0, 0, 1000, 600), 7, largura_min=220, altura=120, espaco=12)
    assert len(celulas) == 7
    for a, b in itertools.combinations(celulas, 2):
        assert not a.colliderect(b)
    assert all(c.width >= 220 for c in celulas)
