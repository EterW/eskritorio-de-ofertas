"""Fase I4: RH com catálogo do agency-agents — contratar, pedir demissão, discutir e brigar.

Tudo com relógio falso (minutos simulados em milissegundos) e sem rede.
"""

from __future__ import annotations

import random
import re

import pytest

from escritorio.orquestrador import agents as ag
from escritorio.orquestrador.catalogo_rh import AREAS, CATALOGO, PERFIS, POR_ID, buscar_vaga
from escritorio.orquestrador.rh import (
    CAPACIDADE_POR_PESSOA,
    Decisao,
    MotorRH,
    falas_discussao,
    interpretar_comando_rh,
)


@pytest.fixture(autouse=True)
def _equipe_original():
    ag.restaurar_equipe_base()
    yield
    ag.restaurar_equipe_base()


class Relogio:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def _agentes(status="TRABALHANDO", ids=None):
    ids = ids or [d["id"] for d in ag.AGENT_DEFINITIONS if d["id"] in ag.AGENT_POSITIONS]
    return [{"id": i, "status": status, "paused": False} for i in ids]


def _motor(**kw):
    rel = Relogio()
    m = MotorRH(rng=random.Random(1), relogio=rel, max_equipe=ag.MAX_EQUIPE, min_equipe=ag.MIN_EQUIPE,
                nucleo=ag.NUCLEO | set(ag.REAL_AGENT_IDS), **kw)
    return m, rel


def _passar(m, rel, agentes, segundos, passo=5.0, mesas=2):
    decisoes = []
    t = 0.0
    while t < segundos:
        rel.t += passo
        m.observar(agentes, passo)
        decisoes += m.decidir(agentes, mesas)
        t += passo
    return decisoes


# ===================================================================== catálogo

def test_catalogo_valido_e_com_credito():
    assert len(CATALOGO) >= 20
    assert len({v.id for v in CATALOGO}) == len(CATALOGO)
    for v in CATALOGO:
        assert v.area in AREAS and v.perfil in PERFIS
        assert len(v.nome) <= 12 and len(v.cargo) <= 24, v   # cabe no rótulo do boneco
        assert len(v.tarefas) >= 3
        assert v.url.startswith("https://github.com/msitarzewski/agency-agents/blob/main/")
    assert {v.area for v in CATALOGO} == set(AREAS)


def test_buscar_vaga_por_nome_cargo_e_area():
    assert buscar_vaga("tiktok").id == "tiktok_strategist"
    assert buscar_vaga("preço").id == "pricing_analyst"
    assert buscar_vaga("midia").area == "midia"
    assert buscar_vaga("xyz") is None


# ===================================================================== mesas e equipe

def test_mesas_vagas_e_registro_de_equipe():
    assert sorted(ag.postos_livres()) == ["vaga_1", "vaga_2"]
    assert ag.MAX_EQUIPE == 17
    ag.registrar_agente({"id": "pesquisador", "name": "Pesquisador", "role": "Tendências"}, "vaga_1", ["x"])
    assert ag.postos_livres() == ["vaga_2"] and ag.AGENT_POSITIONS["pesquisador"] == ag.VAGAS["vaga_1"]
    with pytest.raises(ValueError):
        ag.registrar_agente({"id": "outro", "name": "O", "role": "r"}, "vaga_1")  # mesa ocupada
    ag.remover_agente("clonador")
    assert "clonador" in ag.postos_livres()           # a mesa dele vira vaga
    with pytest.raises(ValueError):
        ag.remover_agente("verificador")              # núcleo nunca sai
    ag.restaurar_equipe_base()
    assert "pesquisador" not in ag.AGENT_POSITIONS and "clonador" in ag.AGENT_POSITIONS


def test_mesa_vaga_continua_desenhada_e_navegavel():
    from escritorio.ui.planta import grade, mesas
    assert len(mesas()) == len(ag.POSTOS)
    assert "vaga_1" in mesas() and "vaga_2" in mesas()
    g = grade()
    for pos in ag.VAGAS.values():
        assert g.caminho(ag.AGENT_POSITIONS["minerador"], pos)


# ===================================================================== motor

def test_fila_alta_contrata_da_area_em_falta_e_respeita_mesas():
    m, rel = _motor()
    m.adicionar_trabalho(200)
    agentes = _agentes()
    decisoes = _passar(m, rel, agentes, 60)
    assert not [d for d in decisoes if d.tipo == "contratacao"]        # ainda não segurou 90 s
    decisoes = _passar(m, rel, agentes, 60)
    contrata = [d for d in decisoes if d.tipo == "contratacao"]
    assert len(contrata) == 1 and contrata[0].vaga is not None
    assert not [d for d in _passar(m, rel, agentes, 60) if d.tipo == "contratacao"]  # intervalo de 3 min
    m2, rel2 = _motor()
    m2.adicionar_trabalho(200)
    assert not [d for d in _passar(m2, rel2, agentes, 300, mesas=0) if d.tipo == "contratacao"]


def test_esgotado_pede_demissao_mas_nucleo_nunca():
    m, rel = _motor()
    m.adicionar_trabalho(300)
    agentes = _agentes()
    m.observar(agentes, 1)
    for aid in m.humor:
        m.humor[aid].estresse = 95.0
    decisoes = _passar(m, rel, agentes, 120)
    saidas = [d for d in decisoes if d.tipo == "demissao"]
    assert saidas and all(d.agente not in ag.NUCLEO for d in saidas)
    assert saidas[0].motivo == "esgotamento"


def test_sem_trabalho_alguem_pede_demissao():
    m, rel = _motor()
    agentes = _agentes(status="PARADO")
    decisoes = _passar(m, rel, agentes, 9 * 60)
    assert not [d for d in decisoes if d.tipo == "demissao"]   # 9 min ainda é pouco
    decisoes = _passar(m, rel, agentes, 3 * 60)
    saidas = [d for d in decisoes if d.tipo == "demissao"]
    assert len(saidas) == 1 and saidas[0].motivo == "sem trabalho"
    assert saidas[0].agente not in ag.NUCLEO


def test_equipe_minima_ninguem_sai():
    m, rel = _motor()
    poucos = _agentes(status="PARADO", ids=list(ag.AGENT_POSITIONS)[: ag.MIN_EQUIPE])
    assert not [d for d in _passar(m, rel, poucos, 30 * 60) if d.tipo == "demissao"]


def test_rh_manual_nao_decide_sozinho():
    m, rel = _motor(automatico=False)
    m.adicionar_trabalho(500)
    assert _passar(m, rel, _agentes(), 600) == []


def test_perfis_que_batem_de_frente_discutem_e_estressados_brigam():
    m, rel = _motor()
    agentes = _agentes(ids=["minerador", "funil"])  # acelerado × detalhista
    m.observar(agentes, 1)
    m.humor["minerador"].estresse = m.humor["funil"].estresse = 60
    discussoes = [d for d in _passar(m, rel, agentes, 600) if d.tipo == "discussao"]
    assert discussoes and not discussoes[0].briga
    m.humor["minerador"].estresse = m.humor["funil"].estresse = 85
    rel.t += 200
    brigas = [d for d in m.decidir(agentes, 0) + _passar(m, rel, agentes, 600) if d.tipo == "discussao" and d.briga]
    assert brigas and len(brigas[0].falas) == 3


def test_falas_sem_numeros_inventados():
    for pa in PERFIS:
        for pb in PERFIS:
            for briga in (False, True):
                for _, texto in falas_discussao("a", "b", pa, pb, briga):
                    assert not re.search(r"\d", texto)


def test_demanda_dosa_trabalho_e_pausa_na_simulacao():
    class Repo:
        def __getattr__(self, _):
            return lambda *a, **k: None

    sim = ag.AgentSimulator(Repo(), emit=lambda *a: None, rng=random.Random(2))
    rt = next(iter(sim.runtimes.values()))

    def proporcao(d):
        sim.demanda = lambda: d
        n = 0
        for i in range(3000):
            rt.status, rt.tick = ag.STATUS_PARADO, i + 1
            n += sim._next_status(rt) == ag.STATUS_TRABALHANDO
        return n / 3000

    assert proporcao(1.0) > proporcao(0.0) + 0.2


def test_fila_esvazia_com_gente_trabalhando():
    m, rel = _motor()
    m.adicionar_trabalho(10)
    _passar(m, rel, _agentes(), 60)
    trabalhando = len(_agentes())
    assert m.fila == pytest.approx(max(0.0, 10 - trabalhando * CAPACIDADE_POR_PESSOA), abs=0.5)


def test_comandos_de_rh():
    assert interpretar_comando_rh("/rh") == ("rh_status", None)
    assert interpretar_comando_rh("/rh manual") == ("rh_auto", False)
    assert interpretar_comando_rh("/contratar tiktok") == ("rh_contratar", "tiktok")
    assert interpretar_comando_rh("/contratar") == ("rh_contratar", None)
    assert interpretar_comando_rh("/demitir Radar") == ("rh_demitir", "Radar")
    assert isinstance(interpretar_comando_rh("/demitir"), str)
    assert interpretar_comando_rh("oi diretor") is None


# ===================================================================== orquestrador (aplicar e salvar)

def _orq(repository):
    from escritorio.orquestrador.orchestrator import OfficeOrchestrator

    o = OfficeOrchestrator.__new__(OfficeOrchestrator)
    o.repository = repository
    o._rh, _ = _motor()
    o._simulator = None
    o._simulation_tasks = []
    o.eventos = []
    o._emit = lambda tipo, dados: o.eventos.append((tipo, dados))
    o._emit_snapshot = lambda: None
    repository.seed_agents(ag.AGENT_DEFINITIONS)
    return o


def test_contratar_e_demitir_salvam_e_restauram_a_equipe(repository):
    o = _orq(repository)
    texto = o._aplicar_rh(Decisao("contratacao", vaga=POR_ID["tiktok_strategist"], motivo="teste"))
    assert "TikTok" in texto and "tiktok_strategist" in ag.AGENT_POSITIONS
    assert repository.get_agent("tiktok_strategist") is not None
    o._aplicar_rh(Decisao("demissao", "clonador", motivo="esgotamento"))
    assert "clonador" not in ag.AGENT_POSITIONS
    tipos = [d["tipo"] for t, d in o.eventos if t == "rh"]
    assert tipos == ["contratacao", "demissao"]
    salvo = repository.get_state("rh_equipe")
    assert salvo["desligados"] == ["clonador"] and salvo["contratados"][0]["vaga"] == "tiktok_strategist"
    # reabrir o app: a equipe volta como estava
    ag.restaurar_equipe_base()
    o2 = _orq(repository)
    o2._restaurar_equipe()
    assert "tiktok_strategist" in ag.AGENT_POSITIONS and "clonador" not in ag.AGENT_POSITIONS


def test_discussao_vira_conversa_com_tom(repository):
    o = _orq(repository)
    o._aplicar_rh(Decisao("discussao", "minerador", "funil", briga=True,
                          falas=falas_discussao("minerador", "funil", "acelerado", "detalhista", True)))
    conversa = next(d for t, d in o.eventos if t == "conversa")
    assert conversa["tom"] == "briga" and len(conversa["falas"]) == 3


# ===================================================================== tela

def test_contratado_entra_pela_porta_e_quem_sai_vai_ate_a_porta():
    from escritorio.ui.planta import PONTO_PORTA
    from escritorio.ui.vida import VidaEscritorio

    vida = VidaEscritorio()
    base = [{"id": i, "status": "TRABALHANDO", "name": i} for i in ag.AGENT_POSITIONS]
    vida.sincronizar(base)
    ag.registrar_agente({"id": "pesquisador", "name": "Pesquisador", "role": "Tendências"}, "vaga_1")
    vida.sincronizar([*base, {"id": "pesquisador", "status": "TRABALHANDO", "name": "Pesquisador"}])
    novo = vida.atores["pesquisador"]
    assert (int(novo.x), int(novo.y)) == PONTO_PORTA and novo.missao == "chegando"
    for _ in range(600):
        vida.atualizar(0.05)
    assert vida.atores["pesquisador"].missao is None and vida.atores["pesquisador"].sentado
    ag.remover_agente("clonador")
    sem = [a for a in base if a["id"] != "clonador"] + [{"id": "pesquisador", "status": "TRABALHANDO"}]
    vida.sincronizar(sem)
    assert vida.atores["clonador"].missao == "saindo"
    assert vida.ultimos_dados["clonador"]["name"] == "clonador"
    for _ in range(800):
        vida.atualizar(0.05)
        vida.sincronizar(sem)
    assert "clonador" not in vida.atores


def test_briga_acontece_no_lugar_mesmo_com_os_dois_ocupados():
    from escritorio.ui.vida import VidaEscritorio

    vida = VidaEscritorio()
    vida.sincronizar([{"id": i, "status": "TRABALHANDO"} for i in ag.AGENT_POSITIONS])
    vida.atores["minerador"].missao = "entrega"   # ocupado: conversa normal é recusada
    falas = falas_discussao("minerador", "funil", "acelerado", "detalhista", True)
    assert not vida.iniciar_conversa("minerador", "funil", falas, tom="briga")
    assert vida.falar_no_lugar("minerador", "funil", falas, tom="briga")
    vida.atualizar(0.05)
    falando = [a for a in vida.atores.values() if a.fala is not None]
    assert falando and falando[0].fala.tom == "briga"
    assert vida.atores["minerador"].missao == "entrega"   # não larga o que estava fazendo


def test_cartao_do_agente_mostra_humor_e_origem():
    import pygame

    from escritorio.ui import tema
    from escritorio.ui.scene import draw_agent_detail

    pygame.init()
    sup = pygame.Surface((tema.LARGURA, tema.ALTURA))
    snap = {"rh": {"humor": {"tiktok_strategist": {"estresse": 82, "satisfacao": 40, "perfil": "acelerado",
                                                   "origem": "marketing/marketing-tiktok-strategist"}}}}
    agente = {"id": "tiktok_strategist", "name": "TikTok", "role": "Conteúdo para TikTok", "status": "TRABALHANDO"}
    draw_agent_detail(sup, agente, [], snapshot=snap)   # não pode quebrar
    draw_agent_detail(sup, {**agente, "id": "minerador"}, [], snapshot=snap)  # sem humor: some a linha
