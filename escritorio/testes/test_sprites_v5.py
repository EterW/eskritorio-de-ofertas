"""Sprites v5: acessório de cada função, roupa sombreada, alongar, pausas variadas e rótulos sem sobrepor."""

from __future__ import annotations

import itertools

import pygame
import pytest

from escritorio.orquestrador.agents import AGENT_POSITIONS
from escritorio.ui import scene
from escritorio.ui.sprites import gerador
from escritorio.ui.vida import Ator


def _grade(agent_id: str, anim: str = "idle_baixo", quadro: int = 0) -> gerador._Grade:
    return gerador._desenhar(gerador.VISUAIS[agent_id], anim, quadro)


def _cores_na_area(g: gerador._Grade, x0: int, y0: int, x1: int, y1: int) -> set[gerador.Cor]:
    return {g.px[y][x] for y in range(y0, y1) for x in range(x0, x1) if g.px[y][x] is not None}


def test_versao_nova_invalida_o_cache() -> None:
    assert gerador.VERSAO >= 5


@pytest.mark.parametrize(("agente", "item"), [
    ("tesoureiro", "calculadora"), ("analista_metricas", "grafico"), ("radar", "lupa"),
    ("verificador", "prancheta"),
])
def test_item_da_funcao(agente: str, item: str) -> None:
    assert gerador.VISUAIS[agente].item == item
    sem_item = gerador._desenhar(gerador.Visual(gerador.VISUAIS[agente].equipe, 0, 0, "curto"), "idle_baixo", 0)
    com_item = _grade(agente)
    area = (11, 10, 16, 19)
    assert _cores_na_area(com_item, *area) != _cores_na_area(sem_item, *area)
    assert gerador.PAPEL in _cores_na_area(com_item, *area) or gerador.GRAVATA in _cores_na_area(com_item, *area)


def test_mensageiro_tem_fone_e_social_tem_visual_proprio() -> None:
    assert gerador.VISUAIS["mensageiro"].acessorio == "headset"
    assert "social" in gerador.VISUAIS and gerador.VISUAIS["social"] != gerador.VISUAL_PADRAO


def test_item_aparece_tambem_andando_de_lado() -> None:
    g = _grade("tesoureiro", "andar_esq", 0)
    assert gerador.PAPEL in _cores_na_area(g, 0, 10, 16, 20)


def test_roupa_tem_sombra_lateral() -> None:
    g = _grade("minerador")
    camisa, sombra = gerador.EQUIPES["prospeccao"]
    assert g.px[12][3] == sombra  # lado do corpo sombreado
    assert g.px[12][8] == camisa


def test_alongar_levanta_os_bracos() -> None:
    assert gerador.ANIMACOES["alongando"][1] == 2
    g = _grade("minerador", "alongando", 0)
    pele = gerador.PELES[gerador.VISUAIS["minerador"].pele]
    assert pele in _cores_na_area(g, 0, 0, 3, 4) and pele in _cores_na_area(g, 13, 0, 16, 4)


def test_folha_tem_todas_as_animacoes_e_cores_da_paleta() -> None:
    folha = gerador.gerar_folha("radar")
    assert folha.get_size() == (gerador.QW * gerador.COLUNAS, gerador.QH * len(gerador.ANIMACOES))
    assert gerador.cores_da_folha(folha) <= gerador.paleta_usada()
    assert len(gerador.paleta_usada()) <= 24


def _ator(aid: str) -> Ator:
    ator = Ator(id=aid, x=0, y=0, status="PARADO", destino=AGENT_POSITIONS.get(aid))
    assert ator.sentado
    return ator


def test_pausas_variadas_e_nao_todas_ao_mesmo_tempo() -> None:
    ids = ["diretor", "minerador", "tendencias", "funil", "numeros", "tesoureiro", "social", "radar"]
    vistas = {scene.pausa_sentado(_ator(a), t) for a in ids for t in range(0, 600, 7)}
    assert {"cafe", "telefone", "alongar"} <= vistas
    for t in range(0, 600, 31):
        no_instante = [scene.pausa_sentado(_ator(a), t) for a in ids]
        assert len(set(no_instante)) > 1


def test_rotulos_desviam_dos_icones_de_estado() -> None:
    agentes = [{"id": "a", "name": "Social", "role": "Roteiros e posts", "x": 300, "y": 300},
               {"id": "b", "name": "Verificador", "role": "Validade", "x": 300, "y": 360}]
    icone = scene.area_icone_estado(300, 360, pausado=True, status="PARADO")
    assert icone is not None
    rotulos = scene.posicionar_rotulos(agentes, obstaculos=[icone])
    for rect in rotulos.values():
        assert not rect.colliderect(icone)
    for (_, ra), (_, rb) in itertools.combinations(rotulos.items(), 2):
        assert not ra.colliderect(rb)


def test_agente_sem_estado_especial_nao_tem_icone() -> None:
    assert scene.area_icone_estado(0, 100, pausado=False, status="TRABALHANDO") is None
    assert isinstance(scene.area_icone_estado(0, 100, pausado=False, status="ERRO"), pygame.Rect)
