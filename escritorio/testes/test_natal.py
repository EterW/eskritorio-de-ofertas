"""Modo Natal: decoração só em tiles livres e fora dos caminhos, liga/desliga tudo, âncora do gorro e FPS."""

from __future__ import annotations

import itertools
import time
from datetime import datetime
from pathlib import Path

import pygame
import pytest

from escritorio.config.settings import Settings
from escritorio.orquestrador import agents as ag
from escritorio.testes.apoio_ui import clicar, frames, montar_app
from escritorio.ui import natal, planta
from escritorio.ui.scene import OfficeScene
from escritorio.ui.sprites import gerador

SNAPSHOT = {"agents": [{"id": aid, "name": aid, "status": "TRABALHANDO" if i % 2 else "PARADO"}
                       for i, aid in enumerate(ag.AGENT_POSITIONS)]}


@pytest.fixture(autouse=True)
def _pygame() -> None:
    pygame.init()


def _celulas(r: pygame.Rect) -> set[tuple[int, int]]:
    c = planta.CELULA
    return {(cx, cy) for cy in range(r.top // c, (r.bottom - 1) // c + 1)
            for cx in range(r.left // c, (r.right - 1) // c + 1)}


def test_decoracao_no_chao_so_em_tiles_livres_e_fora_dos_caminhos() -> None:
    grade = planta.grade()
    pegadas = natal.pegadas_no_chao()
    assert pegadas, "a árvore e os presentes ocupam o chão"
    ocupadas = set().union(*(_celulas(r) for r in pegadas))
    assert all(grade.livre(c) for c in ocupadas)
    for r in pegadas:
        assert r.top >= planta.PISO_Y_MIN
        assert not any(r.colliderect(o) for o in planta.obstaculos())
        assert not any(r.colliderect(m) for m in planta.mesas().values())
        assert not any(r.collidepoint(p) for p in ag.AGENT_POSITIONS.values())
    pontos = [*ag.AGENT_POSITIONS.values(), *ag.VAGAS.values(), planta.PONTO_PORTA, planta.COPA_BALCAO.midbottom,
              planta.BEBEDOURO.midbottom, planta.SOFA.midtop, planta.PORTA_REUNIAO.center,
              planta.PORTA_DIRETOR.center, planta.IMPRESSORA.midbottom, *planta.LUGARES_REUNIAO,
              *planta.FILA_DIRETOR]
    for a, b in itertools.combinations(pontos, 2):
        caminho = grade.caminho(a, b)
        assert not any(r.collidepoint(p) for p in caminho for r in pegadas), f"decoração no caminho {a}→{b}"


def test_neve_tem_no_maximo_150_particulas_reaproveitadas() -> None:
    deco = natal.DecoracaoNatal()
    ids_antes = [id(p) for p in deco.neve]
    sup = pygame.Surface((planta.LARGURA_CENA, planta.ALTURA_CENA))
    for passo in range(400):
        deco.desenhar_fundo(sup, passo * 0.05)
    assert len(deco.neve) <= natal.MAX_NEVE
    assert [id(p) for p in deco.neve] == ids_antes  # nenhuma partícula nova: as mesmas caem de novo
    assert all(any(j.collidepoint(p.x, p.y) for j in natal.vidros_das_janelas()) for p in deco.neve)


def test_alternar_liga_e_desliga_tudo_na_cena() -> None:
    cena = OfficeScene()
    cena.relogio = lambda: datetime(2026, 12, 2, 14, 0)

    def render(ligado: bool) -> pygame.Surface:
        sup = pygame.Surface((cena.width, cena.height))
        cena.draw(sup, SNAPSHOT, agora=10.0, natal=ligado, gorros=frozenset({"funil", "minerador"}))
        return sup

    antes = pygame.image.tobytes(render(False), "RGB")
    ligado = pygame.image.tobytes(render(True), "RGB")
    depois = pygame.image.tobytes(render(False), "RGB")
    assert ligado != antes
    assert depois == antes  # desligar remove tudo, sem reiniciar


@pytest.mark.parametrize("anim", list(gerador.ANIMACOES))
def test_ancora_do_gorro_segue_a_cabeca_em_todas_as_animacoes(anim: str) -> None:
    linha, n = gerador.ANIMACOES[anim]
    folha = gerador.gerar_folha("minerador")  # cabelo curto: o topo do cabelo é o topo da cabeça
    for quadro in range(n):
        recorte = folha.subsurface(pygame.Rect(quadro * gerador.QW, linha * gerador.QH, gerador.QW, gerador.QH))
        # topo do cabelo (colunas do meio da cabeça, sem braços): primeira linha opaca
        topo = min(y for y in range(gerador.QH) for x in range(6, 12) if recorte.get_at((x, y)).a > 0
                   and recorte.get_at((x, y))[:3] != gerador.ESCURO[:3])
        assert topo - 1 == gerador.topo_cabeca(anim, quadro), (anim, quadro)


def test_gorro_por_cima_do_agente_na_posicao_da_cabeca() -> None:
    gorro = natal.Gorros()
    sup = gorro.superficie("andar_esq", balanco=1)
    assert sup.get_width() > 0
    assert gorro.superficie("andar_dir", balanco=1) is not gorro.superficie("andar_esq", balanco=1)
    assert gorro.superficie("andar_esq", balanco=1) is sup  # cache
    x, y = natal.posicao_gorro(pygame.Rect(100, 200, 36, 52), "idle_baixo", 1)
    assert x == 100 + natal.GORRO_DX * gerador.ESCALA
    assert y == 200 + (gerador.topo_cabeca("idle_baixo", 1) + natal.GORRO_DY) * gerador.ESCALA


def test_fps_medio_com_natal_ligado(tmp_path: Path, temp_settings: Settings) -> None:
    app = montar_app(tmp_path, temp_settings)
    try:
        app.ir_para("escritorio")
        frames(app, 5)
        assert app.natal()
        inicio = time.perf_counter()
        frames(app, 300)
        fps = 300 / (time.perf_counter() - inicio)
        assert fps >= 55, f"FPS médio {fps:.1f}"
    finally:
        app.encerrar()


def test_botao_da_barra_alterna_na_hora(tmp_path: Path, temp_settings: Settings) -> None:
    app = montar_app(tmp_path, temp_settings)
    try:
        app.ir_para("escritorio")
        frames(app, 2)
        assert app.natal() and app.ctx.natal
        clicar(app, "Modo Natal")
        frames(app)
        assert not app.natal() and not app.ctx.natal
        clicar(app, "Modo Natal")
        frames(app)
        assert app.natal()
    finally:
        app.encerrar()
