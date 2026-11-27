"""FASE C — sprites, navegação, vida no escritório, conversas e cartão do agente.

Sem rede: a IA das conversas é um gerador falso.
"""

from __future__ import annotations

import asyncio
import math
import os
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame
import pytest

from escritorio.orquestrador.agents import AGENT_DEFINITIONS, AGENT_POSITIONS
from escritorio.orquestrador.conversas import (
    COOLDOWN_S,
    Contexto,
    ServicoConversas,
    falas_por_template,
    falas_sao_honestas,
    interpretar_resposta,
)
from escritorio.ui.planta import FILA_DIRETOR, LUGARES_REUNIAO, grade, mesas
from escritorio.ui.sprites import gerador
from escritorio.ui.vida import MAX_CONVERSAS, VidaEscritorio, assento


@pytest.fixture(autouse=True, scope="module")
def _pygame():
    pygame.init()
    yield


def _agentes(status: str = "TRABALHANDO") -> list[dict]:
    return [{**d, "status": status, "paused": False} for d in AGENT_DEFINITIONS]


def _rodar(vida: VidaEscritorio, segundos: float, passo: float = 1 / 30) -> None:
    for _ in range(int(segundos / passo)):
        vida.atualizar(passo)


# ===================================================================== sprites

def test_folha_tem_todas_as_animacoes_no_tamanho_certo():
    folha = gerador.gerar_folha("minerador")
    assert folha.get_size() == (gerador.QW * gerador.COLUNAS, gerador.QH * len(gerador.ANIMACOES))
    sprites = gerador.Sprites()
    for anim, (_, n) in gerador.ANIMACOES.items():
        quadros = sprites.quadros("minerador", anim)
        assert len(quadros) == n
        # escala inteira (sem suavização): 18×26 -> 36×52
        assert quadros[0].get_size() == (gerador.QW * gerador.ESCALA, gerador.QH * gerador.ESCALA)


def test_paleta_limitada_a_24_cores():
    assert len(gerador.paleta_usada()) <= 24
    cores = set()
    for item in AGENT_DEFINITIONS:
        cores |= gerador.cores_da_folha(gerador.gerar_folha(item["id"]))
    assert cores <= gerador.paleta_usada()


def test_cada_agente_tem_visual_proprio():
    folhas = {item["id"]: pygame.image.tobytes(gerador.gerar_folha(item["id"]), "RGBA") for item in AGENT_DEFINITIONS}
    assert len(set(folhas.values())) == len(folhas)
    assert gerador.VISUAIS["diretor"].acessorio == "gravata"
    assert gerador.VISUAIS["mensageiro"].acessorio == "headset"
    assert gerador.VISUAIS["verificador"].acessorio == "prancheta"
    assert gerador.VISUAIS["analista_metricas"].acessorio == "oculos"


def test_animacao_de_andar_muda_entre_quadros():
    quadros = gerador.Sprites().quadros("tendencias", "andar_esq")
    bytes_ = [pygame.image.tobytes(q, "RGBA") for q in quadros]
    assert len(set(bytes_)) >= 3


def test_png_do_usuario_tem_prioridade(tmp_path):
    custom = tmp_path / "custom"
    custom.mkdir()
    folha = pygame.Surface((gerador.QW * gerador.COLUNAS, gerador.QH * len(gerador.ANIMACOES)), pygame.SRCALPHA)
    folha.fill((255, 0, 255, 255))
    pygame.image.save(folha, str(custom / "minerador.png"))
    carregada = gerador.carregar_folha("minerador", pasta_custom=custom, pasta_cache=tmp_path / "cache")
    assert carregada.get_at((0, 0))[:3] == (255, 0, 255)
    # tamanho errado é ignorado (cai no gerado)
    pygame.image.save(pygame.Surface((10, 10)), str(custom / "funil.png"))
    gerada = gerador.carregar_folha("funil", pasta_custom=custom, pasta_cache=tmp_path / "cache")
    assert gerada.get_size() == folha.get_size()
    assert (tmp_path / "cache" / f"funil_v{gerador.VERSAO}.png").exists()


# ===================================================================== navegação

def test_todo_posto_alcanca_reuniao_fila_e_outros_postos():
    g = grade()
    destinos = [*AGENT_POSITIONS.values(), *LUGARES_REUNIAO, *FILA_DIRETOR]
    for origem in AGENT_POSITIONS.values():
        for destino in destinos:
            assert g.caminho(origem, destino), (origem, destino)


@pytest.mark.parametrize("origem,destino", [
    ("minerador", "compliance"), ("arquivista", "mensageiro"), ("tesoureiro", "tendencias"),
    ("clonador", "analista_metricas"), ("compliance", "minerador"),
])
def test_caminho_nao_atravessa_mesas_dos_outros(origem, destino):
    """Os pés ficam sob a borda da PRÓPRIA mesa (é onde se senta); as dos outros são sólidas."""
    g = grade()
    todas = mesas()
    tampos = [m.inflate(-4, -6) for aid, m in todas.items() if aid not in (origem, destino)]
    caminho = g.caminho(AGENT_POSITIONS[origem], AGENT_POSITIONS[destino])
    assert caminho
    pontos = [AGENT_POSITIONS[origem], *caminho]
    for (x1, y1), (x2, y2) in zip(pontos, pontos[1:], strict=False):
        passos = max(1, int(math.hypot(x2 - x1, y2 - y1) / 2))
        for i in range(passos + 1):
            x = x1 + (x2 - x1) * i / passos
            y = y1 + (y2 - y1) * i / passos
            assert not any(t.collidepoint(x, y) for t in tampos), (origem, destino, x, y)


def test_mesas_nao_ficam_em_area_solida():
    from escritorio.ui.planta import ARQUIVOS, SALA_DIRETOR

    for aid, mesa in mesas().items():
        assert not mesa.colliderect(ARQUIVOS), aid
        assert not mesa.colliderect(SALA_DIRETOR), aid


# ===================================================================== vida

def test_estado_define_o_destino():
    vida = VidaEscritorio()
    agentes = _agentes()
    agentes[1]["status"] = "REUNIÃO"
    agentes[2]["status"] = "ESPERANDO APROVAÇÃO"
    vida.sincronizar(agentes)
    assert vida.destino_por_status(vida.atores[agentes[0]["id"]]) == AGENT_POSITIONS[agentes[0]["id"]]
    assert vida.destino_por_status(vida.atores[agentes[1]["id"]]) in LUGARES_REUNIAO
    assert vida.destino_por_status(vida.atores[agentes[2]["id"]]) in FILA_DIRETOR


def test_agente_anda_ate_a_reuniao_e_volta_a_sentar():
    vida = VidaEscritorio()
    agentes = _agentes()
    vida.sincronizar(agentes)
    vida.atualizar(0.01)
    funil = vida.atores["funil"]
    assert funil.sentado and funil.animacao() == "digitando"
    assert funil.pos_desenho() == assento("funil")

    next(a for a in agentes if a["id"] == "funil")["status"] = "REUNIÃO"
    vida.sincronizar(agentes)
    vida.atualizar(0.2)
    assert funil.andando and funil.animacao().startswith("andar_")
    _rodar(vida, 15)
    assert (int(funil.x), int(funil.y)) in LUGARES_REUNIAO
    assert not funil.andando

    next(a for a in agentes if a["id"] == "funil")["status"] = "PARADO"
    vida.sincronizar(agentes)
    _rodar(vida, 15)
    assert funil.sentado and funil.animacao() == "idle_baixo"


def test_movimento_tem_velocidade_constante_e_nao_teleporta():
    vida = VidaEscritorio()
    agentes = _agentes()
    vida.sincronizar(agentes)
    vida.atualizar(0.01)
    next(a for a in agentes if a["id"] == "minerador")["status"] = "REUNIÃO"
    vida.sincronizar(agentes)
    ator = vida.atores["minerador"]
    vida.atualizar(1 / 30)
    anterior = (ator.x, ator.y)
    for _ in range(60):
        vida.atualizar(1 / 30)
        passo = math.hypot(ator.x - anterior[0], ator.y - anterior[1])
        assert passo <= 70 / 30 + 0.01
        anterior = (ator.x, ator.y)
    vida.atualizar(5.0)  # janela travou 5 s: o passo é limitado
    assert math.hypot(ator.x - anterior[0], ator.y - anterior[1]) <= 70 * 0.1 + 0.01


def test_conversa_completa_e_cada_um_volta_ao_posto():
    vida = VidaEscritorio()
    vida.sincronizar(_agentes())
    vida.atualizar(0.01, agora=1000.0)
    falas = [("minerador", "Achei uma oferta."), ("verificador", "Vou checar.")]
    assert vida.iniciar_conversa("minerador", "verificador", falas, resumo="Minerador → Verificador")
    assert vida.feed[-1] == "Minerador → Verificador"
    ditas = []
    for _ in range(int(40 * 30)):
        vida.atualizar(1 / 30)
        for aid in ("minerador", "verificador"):
            fala = vida.atores[aid].fala
            if fala and (aid, fala.texto) not in ditas:
                ditas.append((aid, fala.texto))
    assert ditas == falas
    assert not vida.conversas
    _rodar(vida, 20)
    assert vida.atores["minerador"].sentado
    assert vida.atores["verificador"].sentado


def test_limites_de_conversa():
    vida = VidaEscritorio()
    vida.sincronizar(_agentes())
    vida.atualizar(0.01, agora=1000.0)
    f = [("a", "oi"), ("b", "oi")]
    assert vida.iniciar_conversa("minerador", "verificador", f)
    assert vida.iniciar_conversa("funil", "numeros", f)
    assert len(vida.conversas) == MAX_CONVERSAS
    assert not vida.iniciar_conversa("clonador", "compliance", f)      # máximo 2 simultâneas
    _rodar(vida, 40)
    assert not vida.iniciar_conversa("minerador", "tesoureiro", f)     # cooldown de 4 min
    _rodar(vida, 60)
    assert not vida.iniciar_conversa("minerador", "tesoureiro", f)     # 100 s ainda é pouco
    _rodar(vida, 150)
    assert vida.iniciar_conversa("minerador", "tesoureiro", f)


def test_agente_pausado_ou_em_reuniao_nao_conversa():
    vida = VidaEscritorio()
    agentes = _agentes()
    next(a for a in agentes if a["id"] == "minerador")["paused"] = True
    next(a for a in agentes if a["id"] == "funil")["status"] = "REUNIÃO"
    vida.sincronizar(agentes)
    vida.atualizar(0.01, agora=1000.0)
    assert not vida.iniciar_conversa("minerador", "verificador", [("x", "y")])
    assert not vida.iniciar_conversa("funil", "numeros", [("x", "y")])


def test_entrega_anda_fala_e_volta():
    vida = VidaEscritorio()
    vida.sincronizar(_agentes())
    vida.atualizar(0.01)
    assert vida.entrega("minerador", "verificador", "3 oferta(s) nova(s), melhor score 89")
    ator = vida.atores["minerador"]
    falou = False
    for _ in range(30 * 30):
        vida.atualizar(1 / 30)
        if ator.fala and "score 89" in ator.fala.texto:
            falou = True
            alvo = AGENT_POSITIONS["verificador"]
            assert math.hypot(ator.x - alvo[0], ator.y - alvo[1]) < 60
    assert falou
    assert ator.missao is None and ator.sentado
    assert "Minerador → Verificador" in vida.feed[-1]


# ===================================================================== conversas (orquestrador)

def test_template_so_usa_numeros_reais():
    import random

    ctx = Contexto(oferta_nome="Curso X", oferta_score=87, oferta_simulada=False, nicho="Inglês",
                   nicho_calor=72, cpa=26.21, roas=2.63, compras=31)
    rng = random.Random(1)
    for _ in range(30):
        falas = falas_por_template("minerador", "verificador", ctx, rng)
        assert 2 <= len(falas) <= 4
        assert falas_sao_honestas(falas, ctx), falas


def test_sem_dados_nao_cita_numero():
    import random

    falas = falas_por_template("a", "b", Contexto(), random.Random(0))
    assert falas_sao_honestas(falas, Contexto())
    assert not any(ch.isdigit() for _, t in falas for ch in t)


def test_fala_da_ia_com_numero_inventado_e_descartada(repository):
    async def ia_mentirosa(a, b, ctx):
        return [(a, "Nosso ROAS bateu 9,7 ontem!"), (b, "E o CPA caiu para R$ 3,10.")]

    servico = ServicoConversas(repository, gerador_ia=ia_mentirosa)
    agentes = _agentes()
    evento = asyncio.run(servico.proxima(agentes, [], agora=1000.0))
    assert evento is not None and evento["origem"] == "modelo"
    assert "9,7" not in " ".join(f["texto"] for f in evento["falas"])


def test_fala_honesta_da_ia_e_usada(repository):
    async def ia_honesta(a, b, ctx):
        return [(a, "Ainda sem fonte real hoje."), (b, "Então seguimos treinando o fluxo.")]

    servico = ServicoConversas(repository, gerador_ia=ia_honesta)
    evento = asyncio.run(servico.proxima(_agentes(), [], agora=1000.0))
    assert evento["origem"] == "ia"
    assert [f["texto"] for f in evento["falas"]] == ["Ainda sem fonte real hoje.", "Então seguimos treinando o fluxo."]
    assert evento["resumo"].endswith("Ainda sem fonte real hoje.")


def test_servico_respeita_status_cooldown_e_limite(repository):
    servico = ServicoConversas(repository)
    agentes = _agentes("REUNIÃO")
    assert servico.escolher_par(agentes, agora=0.0) is None            # ninguém livre
    agentes = _agentes()
    primeiro = asyncio.run(servico.proxima(agentes, [], agora=1000.0))
    segundo = asyncio.run(servico.proxima(agentes, [], agora=1000.0))
    assert primeiro and segundo
    assert asyncio.run(servico.proxima(agentes, [], agora=1000.0)) is None  # 2 simultâneas
    ocupados = {primeiro["a"], primeiro["b"], segundo["a"], segundo["b"]}
    terceiro = asyncio.run(servico.proxima(agentes, [], agora=1000.0 + 30))
    assert terceiro is None or not ({terceiro["a"], terceiro["b"]} & ocupados)
    assert COOLDOWN_S == 240.0


def test_interpretar_resposta_da_ia():
    texto = "A: Achei a oferta.\nB: Vou validar.\nlixo sem prefixo\nA: Fechado."
    assert interpretar_resposta(texto, "minerador", "verificador") == [
        ("minerador", "Achei a oferta."), ("verificador", "Vou validar."), ("minerador", "Fechado."),
    ]
    assert interpretar_resposta("só uma linha", "a", "b") == []


def test_coleta_gera_entrega_com_numero_real(repository, temp_settings):
    import queue

    from escritorio.orquestrador.offers import OfferCollector
    from escritorio.orquestrador.orchestrator import OfficeOrchestrator

    eventos: queue.Queue = queue.Queue()
    orq = OfficeOrchestrator(repository, temp_settings, eventos)
    orq._collector = OfferCollector(repository)
    orq._simulator = None  # sem snapshot completo neste teste
    orq._handle_collect_offers(4)
    tipos = {}
    while not eventos.empty():
        ev = eventos.get()
        tipos[ev.type] = ev.data
    assert "entrega" in tipos
    relatorio = tipos["pipeline_report"]
    assert tipos["entrega"]["de"] == "minerador" and tipos["entrega"]["para"] == "verificador"
    assert tipos["entrega"]["texto"].startswith(f"{relatorio['total']} oferta(s)")


# ===================================================================== cartão do agente

def test_clique_no_agente_abre_cartao_e_pausar_envia_comando():
    from pygame_gui import UI_BUTTON_PRESSED

    from escritorio.ui.app import OfficeApp

    chamadas = []
    botao_pausa, botao_hist, botao_fechar = object(), SimpleNamespace(set_text=lambda t: None), object()
    fake = SimpleNamespace(
        send_button=object(), pause_button=botao_pausa, history_button=botao_hist, close_button=botao_fechar,
        selected_id="funil", mostrar_historico=False, action_buttons={},
        orchestrator=SimpleNamespace(toggle_agent=lambda aid: chamadas.append(aid)),
        _set_overlay_buttons_visible=lambda v: None,
    )
    OfficeApp._handle_ui_event(fake, SimpleNamespace(type=UI_BUTTON_PRESSED, ui_element=botao_pausa))
    assert chamadas == ["funil"]
    OfficeApp._handle_ui_event(fake, SimpleNamespace(type=UI_BUTTON_PRESSED, ui_element=botao_hist))
    assert fake.mostrar_historico is True
    OfficeApp._handle_ui_event(fake, SimpleNamespace(type=UI_BUTTON_PRESSED, ui_element=botao_fechar))
    assert fake.selected_id is None


def test_cartao_mostra_ia_honesta():
    from escritorio.ui.scene import ia_do_agente

    snap = {"ia": {"ultimo": "ollama", "ultimo_modelo": "qwen3:4b-instruct"}}
    assert ia_do_agente({"id": "diretor"}, snap) == "Ollama · qwen3:4b-instruct"
    assert ia_do_agente({"id": "minerador"}, snap) == "não usa IA (regras e coletores)"


def test_cena_desenha_com_vida_e_hitbox_segue_o_agente():
    from escritorio.ui.scene import OfficeScene

    cena = OfficeScene()
    sup = pygame.Surface((cena.width, cena.height))
    vida = VidaEscritorio()
    agentes = _agentes()
    vida.sincronizar(agentes)
    vida.atualizar(0.01)
    hit = dict(cena.draw(sup, {"agents": agentes}, vida=vida))
    sx, sy = assento("funil")
    assert hit["funil"].collidepoint(sx, sy - 20)
    next(a for a in agentes if a["id"] == "funil")["status"] = "REUNIÃO"
    vida.sincronizar(agentes)
    _rodar(vida, 15)
    hit = dict(cena.draw(sup, {"agents": agentes}, vida=vida))
    fx, fy = vida.atores["funil"].pos_desenho()
    assert hit["funil"].collidepoint(fx, fy - 20)


def test_prints_da_fase_c(tmp_path):
    from escritorio.ui.prints import salvar_prints_agentes

    nomes = {p.name for p in salvar_prints_agentes(tmp_path)}
    assert {"agentes.png", "agentes_andando_1.png", "agentes_andando_4.png"} <= nomes
