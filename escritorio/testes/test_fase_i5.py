"""Fase I5: squads com checkpoints (ideia do opensquad). IA falsa, sem rede."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pygame
import pytest

from escritorio.orquestrador import agents as ag
from escritorio.orquestrador.manuais import MANUAIS
from escritorio.orquestrador.squads import (
    MODELOS,
    MotorSquads,
    Squad,
    escolher_modelo,
    filtrar_numeros,
    interpretar_comando_squad,
    montar_squad,
)


@pytest.fixture(autouse=True)
def _equipe_original():
    ag.restaurar_equipe_base()
    yield
    ag.restaurar_equipe_base()


def _ia(resposta="Resultado da etapa."):
    chamadas = []

    async def executor(sistema, prompt):
        chamadas.append((sistema, prompt))
        return resposta

    return executor, chamadas


async def _sem_ia(sistema, prompt):
    return None


OFERTA = {"name": "Mentoria carreira", "score": 89, "price": 223.12, "simulada": True}
PERMITIDOS = {"89", "223.12", "223,12"}


# ===================================================================== Arquiteto

@pytest.mark.parametrize("pedido,modelo", [
    ("anúncios para a melhor oferta", "anuncios"),
    ("validar se essa oferta vale a pena", "pesquisa"),
    ("roteiros de Reels e TikTok para o nicho", "conteudo"),
    ("mensagens de lançamento no WhatsApp", "lancamento"),
    ("qualquer coisa", "anuncios"),
])
def test_arquiteto_escolhe_o_modelo_pelo_pedido(pedido, modelo):
    assert escolher_modelo(pedido).id == modelo


def test_todo_modelo_tem_checkpoint_e_manual_valido():
    for m in MODELOS.values():
        assert any(e["tipo"] == "checkpoint" for e in m.etapas)
        assert m.etapas[-1]["tipo"] == "checkpoint"   # nada sai sem a sua aprovação final
        for e in m.etapas:
            if e["tipo"] == "trabalho":
                assert e["manual"] in MANUAIS


def test_contratado_da_area_tem_prioridade_na_etapa():
    s = montar_squad("anúncios", list(ag.AGENT_POSITIONS))
    assert next(e for e in s.etapas if e.id == "copy").agente == "clonador"
    s2 = montar_squad("anúncios", [*ag.AGENT_POSITIONS, "tiktok_strategist"])
    assert next(e for e in s2.etapas if e.id == "copy").agente == "tiktok_strategist"


# ===================================================================== fluxo

def test_fluxo_completo_com_checkpoints_e_refazer():
    m = MotorSquads()
    s = m.criar("anúncios para a melhor oferta", list(ag.AGENT_POSITIONS))
    ia, chamadas = _ia()
    assert s.estado == "aguardando_design"
    asyncio.run(m.avancar(s, ia, OFERTA, PERMITIDOS))
    assert chamadas == []                       # não roda nada antes de aprovar o desenho
    assert m.aprovar(s)
    asyncio.run(m.avancar(s, ia, OFERTA, PERMITIDOS))
    assert s.estado == "aguardando_aprovacao" and s.etapa_atual().id == "escolha"
    assert len(chamadas) == 2                   # pesquisa + ângulos, e PAROU
    assert m.refazer(s, "quero um ângulo mais leve")
    asyncio.run(m.avancar(s, ia, OFERTA, PERMITIDOS))
    assert s.etapa_atual().id == "escolha" and len(chamadas) == 3
    assert "quero um ângulo mais leve" in chamadas[-1][1]   # o comentário chega na IA
    m.aprovar(s, "ângulo 1")
    asyncio.run(m.avancar(s, ia, OFERTA, PERMITIDOS))
    assert s.etapa_atual().id == "final" and s.estado == "aguardando_aprovacao"
    m.aprovar(s)
    asyncio.run(m.avancar(s, ia, OFERTA, PERMITIDOS))
    assert s.estado == "concluido"


def test_sem_ia_para_com_erro_e_tenta_de_novo():
    m = MotorSquads()
    s = m.criar("anúncios", list(ag.AGENT_POSITIONS))
    m.aprovar(s)
    asyncio.run(m.avancar(s, _sem_ia, OFERTA, PERMITIDOS))
    assert s.estado == "erro" and "Sem IA" in s.motivo and s.etapas[0].estado == "erro"
    ia, _ = _ia()
    assert m.aprovar(s)                         # "Tentar de novo"
    asyncio.run(m.avancar(s, ia, OFERTA, PERMITIDOS))
    assert s.estado == "aguardando_aprovacao"


def test_parar_no_meio_nao_grava_resultado():
    m = MotorSquads()
    s = m.criar("anúncios", list(ag.AGENT_POSITIONS))
    m.aprovar(s)

    async def lenta(sistema, prompt):
        m.parar(s)  # o dono parou enquanto a IA pensava
        return "não deveria entrar"

    asyncio.run(m.avancar(s, lenta, OFERTA, PERMITIDOS))
    assert s.estado == "parado" and not s.etapas[0].saida


def test_prompt_leva_manual_dados_e_marca_simulada():
    m = MotorSquads()
    s = m.criar("anúncios", list(ag.AGENT_POSITIONS))
    sistema, prompt = m.prompt_etapa(s, s.etapas[0], OFERTA)
    assert "Nunca invente" in sistema and "Pesquisa:" in sistema
    assert "Mentoria carreira" in prompt and "SIMULADA" in prompt
    _, sem = m.prompt_etapa(s, s.etapas[0], None)
    assert "nenhuma oferta" in sem


def test_trava_corta_numero_que_nao_esta_nos_dados():
    texto = "Gancho forte\nPreço: R$ 223,12\nAumente seu salário em 300%!\nSó 3 passos\nScore 89 no ranking"
    limpo, removidas = filtrar_numeros(texto, PERMITIDOS)
    assert removidas == 1 and "300%" not in limpo
    assert "R$ 223,12" in limpo and "3 passos" in limpo and "Score 89" in limpo


def test_squads_sobrevivem_a_fechar_o_app():
    m = MotorSquads()
    s = m.criar("anúncios", list(ag.AGENT_POSITIONS))
    m.aprovar(s)
    s.etapas[0].estado = "rodando"           # fechou no meio
    m2 = MotorSquads()
    m2.carregar(m.to_state())
    volta = m2.squads[s.id]
    assert volta.estado == "erro" and "fechado no meio" in volta.motivo
    assert isinstance(Squad.from_dict(volta.to_dict()), Squad)


def test_comandos_de_squad():
    assert interpretar_comando_squad("/squad anúncios") == ("squad_criar", "anúncios")
    assert isinstance(interpretar_comando_squad("/squad"), str)
    assert interpretar_comando_squad("/aprovar gostei") == ("squad_aprovar", "gostei")
    assert interpretar_comando_squad("/refazer mais curto") == ("squad_refazer", "mais curto")
    assert isinstance(interpretar_comando_squad("/refazer"), str)
    assert interpretar_comando_squad("/parar") == ("squad_parar", "")
    assert interpretar_comando_squad("/rh") is None


# ===================================================================== orquestrador

def _orq(repository, temp_settings, resposta="Feito."):
    from escritorio.orquestrador.orchestrator import OfficeOrchestrator

    o = OfficeOrchestrator.__new__(OfficeOrchestrator)
    o.repository, o.settings = repository, temp_settings
    o._squads = MotorSquads()
    o._simulator = ag.AgentSimulator(repository, emit=lambda *a: None)
    o._rh = None
    o._messenger = None
    o._treasury = None
    o._collector = None
    o._background_tasks = set()
    o.eventos = []
    o._emit = lambda tipo, dados: o.eventos.append((tipo, dados))
    o._emit_snapshot = lambda: None

    async def ia(sistema, prompt):
        return resposta

    o._executor_squad = ia
    repository.seed_agents(ag.AGENT_DEFINITIONS)
    return o


def test_orquestrador_cria_aprova_roda_e_grava_arquivo(repository, temp_settings):
    o = _orq(repository, temp_settings)

    async def cenario():
        await o._handle_squad("squad_criar", "anúncios para a melhor oferta")
        sid = next(iter(o._squads.squads))
        await o._handle_squad("squad_aprovar", sid)
        await asyncio.gather(*list(o._background_tasks))
        return sid

    sid = asyncio.run(cenario())
    s = o._squads.squads[sid]
    assert s.estado == "aguardando_aprovacao"
    assert s.arquivo.endswith(f"squad_{sid}.md")
    conteudo = open(s.arquivo, encoding="utf-8").read()
    assert "Pesquisar público" in conteudo and "opensquad" in conteudo
    avisos = [d["texto"] for t, d in o.eventos if t == "aviso"]
    assert any("Arquiteto montou" in a for a in avisos) and any("precisa de você" in a for a in avisos)
    entregas = [d for t, d in o.eventos if t == "entrega"]
    assert entregas and entregas[0]["de"] == "tendencias"       # passa o trabalho para o próximo
    assert repository.get_state("squads")                         # salvo no banco
    assert not o._simulator.tarefa_fixa                            # ninguém fica preso "ocupado"


# ===================================================================== tela

def test_botao_squads_cabe_na_barra_e_abre_o_painel():
    from escritorio.ui import tema
    from escritorio.ui.app import OfficeApp
    from escritorio.ui.barra import draw_barra_ferramentas, rects_barra
    from escritorio.ui.painel_squads import PAINEL_SQUADS, draw_squads

    r = rects_barra()
    assert r["squads"].right < r["ajuda"].x
    pygame.init()
    chamadas = []
    fake = SimpleNamespace(quadro=tema.Quadro(), estado_painel=SimpleNamespace(menu_ia=False, linha_tempo=False),
                           ajuda_aberta=False, squads_aberto=False, squad_sel=None, acoes_desabilitadas={},
                           orchestrator=SimpleNamespace(squad=lambda c, p: chamadas.append((c, p))),
                           _run_action=lambda k: None)
    sup = pygame.Surface((tema.LARGURA, tema.ALTURA))
    draw_barra_ferramentas(sup, fake.quadro)
    OfficeApp._clique_no_painel(fake, r["squads"].center)
    assert fake.squads_aberto
    m = MotorSquads()
    s = m.criar("anúncios", list(ag.AGENT_POSITIONS))
    snap = {"squads": m.resumo(ag.nome_do_agente)}
    fake.quadro = tema.Quadro()
    draw_squads(sup, fake.quadro, snap, s.id)
    aprovar = next(c for c in fake.quadro.clicaveis if c.acao == "squad" and c.dado[0] == "squad_aprovar")
    OfficeApp._clique_no_painel(fake, aprovar.rect.center)
    assert chamadas == [("squad_aprovar", s.id)]
    OfficeApp._clique_no_painel(fake, (PAINEL_SQUADS.right + 20, PAINEL_SQUADS.bottom + 5))
    assert not fake.squads_aberto                                # clique fora fecha


def test_numeracao_de_lista_nao_derruba_linha_com_numeros_reais():
    linha = "3. Demonstração: 89 de score, preço R$ 223,12 e 30% de comissão"
    limpo, removidas = filtrar_numeros(linha, PERMITIDOS | {"30"})
    assert removidas == 0 and limpo == linha
    _, removidas = filtrar_numeros("2. Garanta já com 5% de desconto", PERMITIDOS)
    assert removidas == 1        # porcentagem inventada, mesmo de um dígito
    _, removidas = filtrar_numeros("Há 10 anos no mercado", PERMITIDOS)
    assert removidas == 1
