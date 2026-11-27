"""FASE B — layout: nada sobreposto, nada cortado sem tooltip, nada de jargão.

Renderiza a UI de verdade (headless) com o mesmo código da janela.
"""

from __future__ import annotations

import itertools
import os
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame
import pytest

from escritorio.ui import tema
from escritorio.ui.dashboard import ABAS, EstadoPainel
from escritorio.ui.prints import renderizar, salvar_prints, snapshot_exemplo
from escritorio.ui.scene import ROTULO_Y_MAX, posicionar_rotulos

PROIBIDOS = ("Fase", "FASE", "DEMONSTRAÇÃO", "estado local", "NÃO NECESSÁRIO", "placeholder", "TODO")


@pytest.fixture(autouse=True, scope="module")
def _pygame():
    # Sem pygame.quit(): outros testes reaproveitam o pygame já iniciado.
    pygame.init()
    yield


def _snapshot_com_funil():
    snap = snapshot_exemplo()
    snap["funil"] = {
        "dias": 7, "desde": "2026-11-19", "impressoes": 125000, "cliques": 2400, "compras": 31,
        "gasto": 812.5, "receita": 2140.0, "gasto_hoje": 96.4, "ctr": 0.0192, "conversao": 0.0129,
        "cpa": 26.21, "roas": 2.63,
    }
    snap["messenger"] = {
        "connected": True, "stats": {"PENDENTE": 2, "ENVIADA": 14, "FALHOU": 1},
        "channels": [{"channel": "telegram", "configured": True}, {"channel": "discord", "configured": False}],
    }
    return snap


def _sobreposicoes(q: tema.Quadro, regioes: tuple[str, ...]) -> list[tuple[str, str]]:
    textos = [(r, t) for reg, r, t in q.textos if reg in regioes]
    conflitos = []
    for (ra, ta), (rb, tb) in itertools.combinations(textos, 2):
        # Margem de 1 px: o retângulo do texto inclui a entrelinha da fonte.
        if ra.inflate(-2, -2).colliderect(rb.inflate(-2, -2)):
            conflitos.append((ta, tb))
    return conflitos


@pytest.mark.parametrize("aba", [chave for chave, _ in ABAS])
@pytest.mark.parametrize("com_dados", [False, True])
def test_painel_sem_texto_sobreposto(aba, com_dados):
    snap = _snapshot_com_funil() if com_dados else snapshot_exemplo()
    _, q = renderizar(snap, aba=aba)
    assert _sobreposicoes(q, ("painel", "topo", "chat")) == []


def test_detalhe_da_oferta_sem_sobreposicao():
    from escritorio.ui.dashboard import draw_dashboard

    sup = pygame.Surface((tema.LARGURA, tema.ALTURA))
    q = tema.Quadro()
    draw_dashboard(sup, snapshot_exemplo(), q, EstadoPainel(aba="ofertas", oferta_id="o2"))
    assert _sobreposicoes(q, ("painel",)) == []
    assert any("Voltar" in t for _, _, t in q.textos)


def test_texto_do_painel_fica_dentro_do_painel():
    for aba, _ in ABAS:
        _, q = renderizar(_snapshot_com_funil(), aba=aba)
        for reg, rect, conteudo in q.textos:
            if reg == "painel":
                assert rect.left >= tema.PAINEL_X and rect.right <= tema.LARGURA, (aba, conteudo, rect)
                assert rect.bottom <= tema.ALTURA, (aba, conteudo, rect)


def test_sem_jargao_de_desenvolvimento_na_tela():
    for aba, _ in ABAS:
        _, q = renderizar(snapshot_exemplo(), aba=aba)
        for _, _, conteudo in q.textos:
            for palavra in PROIBIDOS:
                assert palavra not in conteudo, (aba, conteudo)


def test_sem_dado_mostra_traco_e_nao_zero_inventado():
    _, q = renderizar(snapshot_exemplo(), aba="visao")  # funil=None
    textos = [t for _, _, t in q.textos]
    assert any("Gasto, CPA e ROAS: —" in t for t in textos)
    assert tema.dinheiro(None) == "—"


def test_texto_ajustado_corta_e_registra_tooltip():
    f = tema.fonte(tema.TAM_DADO)
    longo = "Curso de marketing digital para iniciantes completo com bônus"
    cortado, foi = tema.texto_ajustado(f, longo, 120)
    assert foi and cortado.endswith("…")
    assert f.size(cortado)[0] <= 120
    assert tema.texto_ajustado(f, "curto", 120) == ("curto", False)

    sup = pygame.Surface((300, 40))
    q = tema.Quadro()
    tema.texto(sup, q, longo, (0, 0), largura_max=120)
    assert q.tooltip_em((5, 5)) == longo


def test_nome_cortado_na_lista_de_ofertas_tem_tooltip():
    _, q = renderizar(snapshot_exemplo(), aba="ofertas")
    dicas = [t for _, t in q.tooltips]
    assert any(t.startswith("Curso de marketing digital para iniciantes completo") for t in dicas)


def test_rotulos_dos_agentes_nao_se_sobrepoem():
    agentes = snapshot_exemplo()["agents"]
    rotulos = posicionar_rotulos(agentes)
    assert len(rotulos) == len(agentes)
    for (a, ra), (b, rb) in itertools.combinations(rotulos.items(), 2):
        assert not ra.colliderect(rb), (a, b, ra, rb)
    for agente_id, rect in rotulos.items():
        assert rect.bottom <= ROTULO_Y_MAX, (agente_id, rect)


def test_rotulos_resolvem_agentes_colados():
    agentes = [{"id": f"a{i}", "name": f"Agente {i}", "role": "Cargo comprido", "x": 300 + i * 10, "y": 300}
               for i in range(4)]
    rotulos = posicionar_rotulos(agentes)
    for (a, ra), (b, rb) in itertools.combinations(rotulos.items(), 2):
        assert not ra.colliderect(rb), (a, b)


def test_clique_em_aba_e_oferta_muda_o_painel():
    from escritorio.ui.app import OfficeApp

    _, q = renderizar(snapshot_exemplo(), aba="visao")
    fake = SimpleNamespace(quadro=q, estado_painel=EstadoPainel())
    alvo_ia = next(c for c in q.clicaveis if c.acao == "aba" and c.dado == "ia")
    assert OfficeApp._clique_no_painel(fake, alvo_ia.rect.center) is True
    assert fake.estado_painel.aba == "ia"

    _, q2 = renderizar(snapshot_exemplo(), aba="ofertas")
    fake.quadro = q2
    alvo = next(c for c in q2.clicaveis if c.acao == "oferta" and c.dado == "o1")
    OfficeApp._clique_no_painel(fake, alvo.rect.center)
    assert fake.estado_painel.oferta_id == "o1"
    assert OfficeApp._clique_no_painel(fake, (5, 300)) is False  # clique no mapa não é do painel


def test_simuladas_escondidas_quando_existe_oferta_real():
    from escritorio.ui.dashboard import ofertas_visiveis

    snap = snapshot_exemplo()
    snap["pipeline"]["offers"].append({"id": "r1", "name": "Oferta real", "score": 40, "price": 47.0})
    visiveis, mostrar, existe_real = ofertas_visiveis(snap, EstadoPainel())
    assert existe_real and not mostrar
    assert [o["id"] for o in visiveis] == ["r1"]
    visiveis, mostrar, _ = ofertas_visiveis(snap, EstadoPainel(mostrar_simuladas=True))
    assert mostrar and len(visiveis) == 4


def test_chip_de_ia_e_legenda_mostram_quem_respondeu():
    from escritorio.ui.dashboard import legenda_chat

    _, q = renderizar(snapshot_exemplo())
    topo = [t for reg, _, t in q.textos if reg == "topo"]
    assert any(t.startswith("Ollama · 1,8 s · auto") for t in topo)
    assert legenda_chat(snapshot_exemplo()).startswith("respondido por Ollama")


def test_prints_sao_gerados(tmp_path):
    caminhos = salvar_prints(tmp_path)
    nomes = {c.name for c in caminhos}
    assert {"layout_1280.png", "layout_1920.png"} <= nomes
    img = pygame.image.load(str(tmp_path / "layout_1920.png"))
    assert img.get_size() == (1920, 1080)
