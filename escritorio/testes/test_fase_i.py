"""Fase I.1: agentes andam menos e a rodada de ofertas é de minutos, não 1 hora."""

from __future__ import annotations

import random

from escritorio.config.settings import Settings
from escritorio.orquestrador.agents import (
    STATUS_APROVACAO,
    STATUS_REUNIAO,
    STATUS_TRABALHANDO,
    AgentSimulator,
)
from escritorio.orquestrador.pipeline_auto import PipelineAutomatico

ANDAM = {STATUS_REUNIAO, STATUS_APROVACAO}


class _RepoNulo:
    def __getattr__(self, nome):
        return lambda *a, **k: None


def _sim(seed: int = 1) -> AgentSimulator:
    return AgentSimulator(_RepoNulo(), emit=lambda *a, **k: None, rng=random.Random(seed))


def test_quase_sempre_na_mesa_e_nunca_duas_caminhadas_seguidas():
    sim = _sim()
    rt = next(iter(sim.runtimes.values()))
    andou, anterior = 0, rt.status
    for _ in range(2000):
        rt.tick += 1
        rt.status = sim._next_status(rt)
        if rt.status in ANDAM:
            andou += 1
            assert anterior not in ANDAM, "emendou duas caminhadas"
        anterior = rt.status
    assert andou / 2000 < 0.15


def test_estado_dura_dezenas_de_segundos():
    sim = _sim()
    assert min(sim.duracao_estado(STATUS_TRABALHANDO) for _ in range(200)) >= 40
    assert min(sim.duracao_estado(STATUS_REUNIAO) for _ in range(200)) >= 30


def test_limite_de_gente_na_reuniao():
    sim = _sim()
    rts = list(sim.runtimes.values())
    for r in rts[: sim.MAX_EM_REUNIAO]:
        r.status = STATUS_REUNIAO
    livre = rts[-1]
    livre.status = STATUS_TRABALHANDO
    for _ in range(300):
        livre.tick = 1
        assert sim._next_status(livre) != STATUS_REUNIAO


def test_rodada_de_oferta_em_minutos_separada_da_coleta():
    s = Settings.load()
    assert s.rodada_intervalo_min <= s.rodada_intervalo_max <= 15
    pipe = PipelineAutomatico.__new__(PipelineAutomatico)
    pipe.settings, pipe.rng = s, random.Random(3)
    for _ in range(50):
        assert s.rodada_intervalo_min * 60 <= pipe.intervalo_s() <= s.rodada_intervalo_max * 60


# ===================================================================== Fase I2: escritório vivo

import pygame  # noqa: E402
from datetime import datetime  # noqa: E402

from escritorio.orquestrador.agents import AGENT_POSITIONS  # noqa: E402
from escritorio.ui import moveis  # noqa: E402
from escritorio.ui.planta import (  # noqa: E402
    ALTURA_CENA,
    FILA_DIRETOR,
    LARGURA_CENA,
    LUGARES_REUNIAO,
    MESA_DIRETOR,
    MESA_REUNIAO,
    MOVEIS,
    PISO_Y_MIN,
    PORTA_DIRETOR,
    PORTA_REUNIAO,
    PORTA_SAIDA,
    SALA_DIRETOR,
    SALA_REUNIAO,
    grade,
    mesas,
)
from escritorio.ui.scene import OfficeScene, pausa_sentado  # noqa: E402
from escritorio.ui.vida import Ator  # noqa: E402


def test_moveis_no_piso_sem_bater_em_mesa_porta_ou_posto():
    proibidos = [*mesas().values(), MESA_DIRETOR, MESA_REUNIAO, PORTA_SAIDA,
                 PORTA_REUNIAO.inflate(20, 20), PORTA_DIRETOR.inflate(20, 20)]
    pontos = [*AGENT_POSITIONS.values(), *LUGARES_REUNIAO, *FILA_DIRETOR]
    for m in MOVEIS:
        assert 0 <= m.left and m.right <= LARGURA_CENA and m.top >= PISO_Y_MIN and m.bottom <= ALTURA_CENA, m
        assert not any(m.colliderect(p) for p in proibidos), m
        assert not any(m.inflate(16, 16).collidepoint(p) for p in pontos), m
        # ou fica todo dentro de uma sala, ou todo fora (nada atravessando parede)
        for sala in (SALA_DIRETOR, SALA_REUNIAO):
            assert sala.contains(m) or not sala.colliderect(m), (m, sala)


def test_moveis_sao_obstaculos_na_navegacao():
    g = grade()
    for m in MOVEIS:
        assert not g.livre(g.celula(m.center)), m


def test_pausa_alterna_entre_cafe_telefone_alongar_e_nada():
    x, y = AGENT_POSITIONS["minerador"]
    ator = Ator("minerador", float(x), float(y))
    ator.destino = (x, y)
    ator.status = "PARADO"
    assert ator.sentado
    vistos = {pausa_sentado(ator, t) for t in range(0, 300, 5)}
    assert vistos == {"cafe", "telefone", "alongar", None}
    ator.status = "TRABALHANDO"
    assert pausa_sentado(ator, 10) is None  # trabalhando, digita (sem caneca)


def test_janelas_mudam_com_a_hora_e_o_fundo_e_refeito():
    assert moveis.periodo_do_dia(10) == "dia"
    assert moveis.periodo_do_dia(18) == "tarde"
    assert moveis.periodo_do_dia(23) == "noite" and moveis.periodo_do_dia(3) == "noite"
    pygame.init()
    cena = OfficeScene()
    sup = pygame.Surface((cena.width, cena.height))
    hora = {"h": 10}
    cena.relogio = lambda: datetime(2026, 11, 27, hora["h"], 0)
    cena.draw(sup, {"agents": []}, agora=1.0)
    dia = sup.get_at((40, 60))
    hora["h"] = 22
    cena.draw(sup, {"agents": []}, agora=1.0)
    assert sup.get_at((40, 60)) != dia  # o céu escureceu


# ===================================================================== Fase I3: interface profissional

from types import SimpleNamespace  # noqa: E402

from escritorio.ui import tema  # noqa: E402
from escritorio.ui.app import OfficeApp  # noqa: E402
from escritorio.ui.barra import AJUDA_RECT, ajuda_cabe, draw_ajuda, draw_barra_ferramentas, rects_barra  # noqa: E402
from escritorio.ui.prints import renderizar  # noqa: E402


def test_barra_no_topo_logo_abaixo_do_titulo_e_mapa_depois():
    assert tema.ACOES_Y == tema.TOPO_H
    assert tema.MAPA_Y == tema.ACOES_Y + tema.ACOES_H
    assert tema.MAPA_Y + tema.MAPA_H == tema.CHAT_Y


def test_botoes_da_barra_cabem_sem_se_sobrepor():
    rects = list(rects_barra().values())
    for r in rects:
        assert 0 <= r.left and r.right <= tema.MAPA_W
        assert tema.ACOES_Y <= r.top and r.bottom <= tema.ACOES_Y + tema.ACOES_H
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            assert not a.colliderect(b), (a, b)


def _app_falso(**extra):
    chamadas = []
    fake = SimpleNamespace(quadro=tema.Quadro(), estado_painel=SimpleNamespace(menu_ia=False, linha_tempo=False),
                           ajuda_aberta=False, acoes_desabilitadas={"fila": "sem mensageiro"},
                           _run_action=lambda k: chamadas.append(k), **extra)
    pygame.init()
    draw_barra_ferramentas(pygame.Surface((tema.LARGURA, tema.ALTURA)), fake.quadro,
                           desabilitados=fake.acoes_desabilitadas)
    return fake, chamadas


def test_clique_na_barra_dispara_a_acao_e_desabilitado_nao():
    fake, chamadas = _app_falso()
    r = rects_barra()
    assert OfficeApp._clique_no_painel(fake, r["coletar"].center) is True
    assert chamadas == ["coletar"]
    OfficeApp._clique_no_painel(fake, r["fila"].center)
    assert chamadas == ["coletar"]  # "Enviar fila" sem mensageiro não faz nada
    assert any("sem mensageiro" in t for _, t in fake.quadro.tooltips)  # mas explica o porquê


def test_ajuda_abre_pela_barra_e_fecha_com_clique_fora():
    fake, _ = _app_falso()
    OfficeApp._clique_no_painel(fake, rects_barra()["ajuda"].center)
    assert fake.ajuda_aberta
    fake.quadro = tema.Quadro()
    draw_ajuda(pygame.Surface((tema.LARGURA, tema.ALTURA)), fake.quadro)
    OfficeApp._clique_no_painel(fake, AJUDA_RECT.center)       # dentro do cartão: continua aberta
    assert fake.ajuda_aberta
    OfficeApp._clique_no_painel(fake, (AJUDA_RECT.right + 40, AJUDA_RECT.bottom + 40))
    assert not fake.ajuda_aberta
    assert ajuda_cabe()


def test_ia_pensando_aparece_no_topo_e_no_chat_sem_cortar():
    _, q = renderizar(pensando_s=4.2)
    textos = [t for _, _, t in q.textos]
    assert any("pensando 4 s" in t for t in textos)            # chip do topo
    assert any(t.startswith("pensando · 4 s") for t in textos)  # cabeçalho do chat
    assert any(t.startswith("digitando") for t in textos)
    assert not any("pensand…" in t for t in textos)


def test_abas_com_icone_cabem_no_painel():
    from escritorio.ui.dashboard import _larguras_abas
    assert sum(_larguras_abas()) <= tema.PAINEL_W
