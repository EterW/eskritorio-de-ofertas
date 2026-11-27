"""FASE D — trocar de IA pelo painel.

Sem rede: provedores falsos. A UI é renderizada headless com o mesmo código da janela.
"""

from __future__ import annotations

import asyncio
import dataclasses
import os
import queue
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame
import pytest

from escritorio.ia.comandos import COMANDOS_IA, USO_IA, e_comando_ia, interpretar
from escritorio.ia.provedores import CarteiraCreditos
from escritorio.ia.provedores.base import ProvedorIndisponivel, SemIADisponivel
from escritorio.orquestrador.orchestrator import OfficeOrchestrator
from escritorio.testes.test_fase_a import MSG, FakeProvedor
from escritorio.ui import tema
from escritorio.ui.app import OfficeApp
from escritorio.ui.dashboard import EstadoPainel, provedor_para_manual
from escritorio.ui.prints import PERGUNTA_EXEMPLO, renderizar, snapshot_exemplo


@pytest.fixture(autouse=True, scope="module")
def _pygame():
    pygame.init()
    yield


# ===================================================================== comandos do chat

@pytest.mark.parametrize("texto,esperado", [
    ("/ia auto", ("ia_modo", "automatico")),
    ("/ia Groq", ("ia_fixar", "groq")),
    ("/ia claude", ("ia_fixar", "claude_code")),
    ("/ia local", ("ia_fixar", "ollama")),
    ("/ia desligar cf", ("ia_habilitar", {"provedor": "cloudflare", "habilitado": False})),
    ("/ia ligar groq", ("ia_habilitar", {"provedor": "groq", "habilitado": True})),
    ("/ia ordem ollama groq ollama", ("ia_ordem", ["ollama", "groq"])),
    ("/saldo groq 1.200", ("ia_saldo_manual", {"provedor": "groq", "saldo": 1200.0})),
    ("/saldo groq 12,5", ("ia_saldo_manual", {"provedor": "groq", "saldo": 12.5})),
    ("/limiar groq 10%", ("ia_limiar", {"provedor": "groq", "valor": 10.0, "tipo": "percentual"})),
    ("/limiar cloudflare 500", ("ia_limiar", {"provedor": "cloudflare", "valor": 500.0, "tipo": "unidades"})),
])
def test_comandos_validos(texto, esperado):
    assert e_comando_ia(texto)
    assert interpretar(texto) == esperado
    assert esperado[0] in COMANDOS_IA


@pytest.mark.parametrize("texto", [
    "/ia", "/ia xyz", "/ia ligar", "/ia ordem groq foo", "/saldo groq", "/saldo groq -3", "/saldo groq nan",
    "/saldo ollama 10", "/limiar groq 150%", "/limiar ollama 5", "/saldo xyz 10",
])
def test_comandos_invalidos_explicam_o_uso(texto):
    resultado = interpretar(texto)
    assert isinstance(resultado, str) and resultado


def test_texto_normal_nao_e_comando_de_ia():
    assert not e_comando_ia("me traga ofertas")
    assert not e_comando_ia("/importar a.csv")
    assert interpretar("") == USO_IA


# ===================================================================== orquestrador

def _orquestrador(repository, settings, provedores):
    """Orquestrador sem thread, com a carteira real e provedores falsos."""
    events: queue.Queue = queue.Queue()
    orq = OfficeOrchestrator(repository, settings, events)
    carteira = CarteiraCreditos(repository, settings, provedores)
    asyncio.run(carteira.inicializar())
    carteira.habilitados = set(provedores)
    orq._director = SimpleNamespace(_roteador=SimpleNamespace(carteira=carteira))
    carteira.on_troca(orq._ao_trocar_ia)
    return orq, carteira, events


def _eventos(events: queue.Queue) -> list:
    saida = []
    while not events.empty():
        saida.append(events.get_nowait())
    return saida


def _provedores(**kw):
    return {
        "groq": FakeProvedor("groq", **kw.get("groq", {})),
        "ollama": FakeProvedor("ollama", "gratuito_local", **kw.get("ollama", {})),
    }


def test_comando_desconhecido_e_recusado(repository, temp_settings):
    orq = OfficeOrchestrator(repository, temp_settings, queue.Queue())
    with pytest.raises(ValueError):
        orq.ia("ia_apagar_tudo", None)


def test_fixar_muda_modo_e_avisa(repository, temp_settings):
    orq, carteira, events = _orquestrador(repository, temp_settings, _provedores())
    asyncio.run(orq._handle_ia("ia_fixar", "ollama"))
    assert (carteira.modo, carteira.fixado) == ("manual", "ollama")
    avisos = [e for e in _eventos(events) if e.type == "ia_aviso"]
    assert avisos and avisos[-1].data["tom"] == "ok" and "Ollama" in avisos[-1].data["texto"]
    assert orq._ia_status["modo"] == "manual" and orq._ia_status["fixado"] == "ollama"

    asyncio.run(orq._handle_ia("ia_modo", "automatico"))
    assert (carteira.modo, carteira.fixado) == ("automatico", None)


def test_fixar_provedor_inexistente_vira_aviso_de_erro(repository, temp_settings):
    orq, carteira, events = _orquestrador(repository, temp_settings, _provedores())
    asyncio.run(orq._handle_ia("ia_fixar", "nao_existe"))
    avisos = [e for e in _eventos(events) if e.type == "ia_aviso"]
    assert avisos[-1].data["tom"] == "error"
    assert carteira.fixado is None


def test_ordem_e_ligar_desligar(repository, temp_settings):
    orq, carteira, _ = _orquestrador(repository, temp_settings, _provedores())
    asyncio.run(orq._handle_ia("ia_ordem", ["ollama", "groq"]))
    assert carteira.ordem[:2] == ["ollama", "groq"]
    asyncio.run(orq._handle_ia("ia_fixar", "groq"))
    asyncio.run(orq._handle_ia("ia_habilitar", {"provedor": "groq", "habilitado": False}))
    # Desligar o fixado devolve ao automático (senão ficaria sem IA nenhuma).
    assert "groq" not in carteira.habilitados
    assert (carteira.modo, carteira.fixado) == ("automatico", None)
    status = {p["id"]: p["status"] for p in orq._ia_status["provedores"]}
    assert status["groq"] == "desabilitado"


def test_saldo_e_limiar_manuais(repository, temp_settings):
    if "groq" not in temp_settings.ia_saldos:
        pytest.skip("settings sem saldo configurado para o groq")
    orq, carteira, _ = _orquestrador(repository, temp_settings, _provedores())
    asyncio.run(orq._handle_ia("ia_saldo_manual", {"provedor": "groq", "saldo": 321.0}))
    asyncio.run(orq._handle_ia("ia_limiar", {"provedor": "groq", "valor": 10.0, "tipo": "percentual"}))
    info = asyncio.run(carteira.obter_estado_provedor("groq"))
    assert info.saldo_atual == 321.0 and info.fonte_saldo == "manual"
    assert info.limiar_tipo == "percentual"
    assert info.limiar == pytest.approx(info.saldo_inicial * 0.10)


def test_troca_automatica_vira_aviso_na_tela(repository, temp_settings):
    provedores = _provedores(groq={"erro": ProvedorIndisponivel("caiu")})
    orq, carteira, events = _orquestrador(repository, temp_settings, provedores)
    carteira.ordem = ["groq", "ollama"]
    resposta = asyncio.run(carteira.escolher_e_executar(MSG, sistema="s", max_tokens=10))
    assert resposta.provedor == "ollama"
    trocas = [e for e in _eventos(events) if e.type == "ia_troca"]
    assert trocas and trocas[0].data["de"] == "groq" and trocas[0].data["para"] == "ollama"
    assert "caiu" in trocas[0].data["texto"]


def _manual_com_groq_quebrado(repository, settings):
    provedores = _provedores(groq={"erro": ProvedorIndisponivel("limite atingido")})
    orq, carteira, events = _orquestrador(repository, settings, provedores)
    asyncio.run(carteira.fixar_provedor("groq"))
    with pytest.raises(SemIADisponivel):
        asyncio.run(carteira.escolher_e_executar(MSG, sistema="s", max_tokens=10))
    return orq, carteira, events


def test_modo_manual_pergunta_antes_de_trocar(repository, temp_settings):
    settings = dataclasses.replace(temp_settings, manual_com_rede_de_seguranca=False)
    orq, carteira, events = _manual_com_groq_quebrado(repository, settings)
    _eventos(events)
    asyncio.run(orq._perguntar_troca_manual("me traga ofertas"))
    perguntas = [e for e in _eventos(events) if e.type == "ia_pergunta_troca"]
    assert len(perguntas) == 1
    dados = perguntas[0].data
    assert (dados["de"], dados["para"], dados["texto"]) == ("groq", "ollama", "me traga ofertas")
    assert "limite atingido" in dados["pergunta"] and "Ollama" in dados["pergunta"]
    assert carteira.fixado == "groq"  # nada muda sem a resposta do dono


def test_com_rede_de_seguranca_nao_pergunta(repository, temp_settings):
    settings = dataclasses.replace(temp_settings, manual_com_rede_de_seguranca=True)
    orq, carteira, events = _orquestrador(repository, settings, _provedores())
    asyncio.run(carteira.fixar_provedor("groq"))
    asyncio.run(orq._perguntar_troca_manual("oi"))
    assert not [e for e in _eventos(events) if e.type == "ia_pergunta_troca"]


def test_responder_trocar_fixa_e_repete_o_pedido(repository, temp_settings):
    settings = dataclasses.replace(temp_settings, manual_com_rede_de_seguranca=False)
    orq, carteira, events = _manual_com_groq_quebrado(repository, settings)
    repetidos: list[str] = []

    async def fake_chat(texto):
        repetidos.append(texto)

    orq._handle_chat = fake_chat
    asyncio.run(orq._handle_ia("ia_responder_troca", {"trocar": True, "para": "ollama", "texto": "oi"}))
    assert carteira.fixado == "ollama" and repetidos == ["oi"]

    asyncio.run(orq._handle_ia("ia_responder_troca", {"trocar": False, "para": "groq", "texto": "oi"}))
    assert carteira.fixado == "ollama" and repetidos == ["oi"]
    assert "Nada foi trocado" in [e for e in _eventos(events) if e.type == "ia_aviso"][-1].data["texto"]


# ===================================================================== interface

class FakeOrq:
    def __init__(self) -> None:
        self.chamadas: list[tuple] = []

    def ia(self, comando, payload=None):
        self.chamadas.append((comando, payload))


def _fake_app(q, **extra):
    return SimpleNamespace(quadro=q, estado_painel=EstadoPainel(**extra), orchestrator=FakeOrq(),
                           chat_entry=None, pergunta_troca=None, _toast=lambda *a, **k: None)


def test_chip_abre_menu_e_escolher_provedor_fixa():
    _, q = renderizar(snapshot_exemplo())
    app = _fake_app(q)
    chip = next(c for c in q.clicaveis if c.acao == "menu_ia")
    assert OfficeApp._clique_no_painel(app, chip.rect.center) is True
    assert app.estado_painel.menu_ia is True

    _, q = renderizar(snapshot_exemplo(), menu_ia=True)
    app.quadro = q
    alvo = next(c for c in q.clicaveis if c.acao == "ia" and c.dado == ("ia_fixar", "groq"))
    OfficeApp._clique_no_painel(app, alvo.rect.center)
    assert app.orchestrator.chamadas == [("ia_fixar", "groq")]
    assert app.estado_painel.menu_ia is False


def test_clique_fora_fecha_o_menu_sem_acionar_o_que_esta_atras():
    _, q = renderizar(snapshot_exemplo(), menu_ia=True)
    app = _fake_app(q, menu_ia=True)
    aba = next(c for c in q.clicaveis if c.acao == "aba" and c.dado == "ofertas")
    assert OfficeApp._clique_no_painel(app, aba.rect.center) is True
    assert app.estado_painel.menu_ia is False and app.estado_painel.aba == "visao"


def test_menu_tem_automatico_todos_provedores_e_painel():
    snap = snapshot_exemplo()
    _, q = renderizar(snap, menu_ia=True)
    dados = {c.dado for c in q.clicaveis if c.acao == "ia"}
    assert ("ia_modo", "automatico") in dados
    for p in snap["ia"]["provedores"]:
        assert ("ia_fixar", p["id"]) in dados
    assert any(c.acao == "aba" and c.dado == "ia" for c in q.clicaveis)


def test_painel_ia_botoes_de_ordem():
    snap = snapshot_exemplo()
    ids = [p["id"] for p in snap["ia"]["provedores"]]
    _, q = renderizar(snap, aba="ia")
    ordens = [c.dado[1] for c in q.clicaveis if c.acao == "ia" and c.dado[0] == "ia_ordem"]
    # 4 provedores: 3 "subir" + 3 "descer" ativos (o 1º não sobe, o último não desce).
    assert len(ordens) == 6
    assert [ids[1], ids[0], *ids[2:]] in ordens
    assert all(sorted(o) == sorted(ids) for o in ordens)


def test_painel_ia_manual_e_ligar():
    snap = snapshot_exemplo()
    _, q = renderizar(snap, aba="ia")
    dados = [c.dado for c in q.clicaveis if c.acao == "ia"]
    assert ("ia_fixar", "ollama") in dados  # botão "Manual" fixa o último usado
    assert ("ia_habilitar", {"provedor": "groq", "habilitado": True}) in dados
    assert ("ia_habilitar", {"provedor": "ollama", "habilitado": False}) in dados
    assert any(c.acao == "preencher" and c.dado == "/saldo groq " for c in q.clicaveis)
    assert not any(c.acao == "preencher" and "ollama" in c.dado for c in q.clicaveis)


def test_provedor_para_manual_sem_ninguem_pronto():
    assert provedor_para_manual({"provedores": [{"id": "groq", "status": "offline"}]}) is None
    assert provedor_para_manual({"ultimo": "groq"}) == "groq"


def test_pergunta_trocar_e_manter():
    _, q = renderizar(snapshot_exemplo(), pergunta=PERGUNTA_EXEMPLO)
    for escolha in (True, False):
        app = _fake_app(q)
        app.pergunta_troca = dict(PERGUNTA_EXEMPLO)
        alvo = next(c for c in q.clicaveis if c.acao == "troca_resp" and c.dado is escolha)
        OfficeApp._clique_no_painel(app, alvo.rect.center)
        assert app.orchestrator.chamadas == [
            ("ia_responder_troca", {"trocar": escolha, "para": "ollama", "texto": "oi"})]
        assert app.pergunta_troca is None


@pytest.mark.parametrize("regiao,kwargs", [
    ("menu_ia", {"menu_ia": True}),
    ("pergunta", {"pergunta": PERGUNTA_EXEMPLO}),
    ("painel", {"aba": "ia"}),
])
def test_novos_elementos_sem_texto_sobreposto(regiao, kwargs):
    from escritorio.testes.test_layout import _sobreposicoes

    _, q = renderizar(snapshot_exemplo(), **kwargs)
    assert _sobreposicoes(q, (regiao,)) == []


def test_textos_do_menu_ficam_dentro_do_menu():
    from escritorio.ui.dashboard import rect_menu_ia

    snap = snapshot_exemplo()
    _, q = renderizar(snap, menu_ia=True)
    caixa = rect_menu_ia(snap)
    for reg, rect, texto in q.textos:
        if reg == "menu_ia":
            assert caixa.contains(rect), texto


def test_chat_aceita_comandos_de_ia():
    app = SimpleNamespace(messages=[], orchestrator=FakeOrq(), pending_chat=False)
    OfficeApp._submit_text(app, "/ia ollama")
    assert app.orchestrator.chamadas == [("ia_fixar", "ollama")]
    OfficeApp._submit_text(app, "/saldo ollama 3")
    assert app.messages[-1]["local"] and "não tem saldo" in app.messages[-1]["content"]
    assert len(app.orchestrator.chamadas) == 1


def test_ctrl_i_abre_o_painel_de_ia(monkeypatch):
    monkeypatch.setattr(pygame.key, "get_mods", lambda: pygame.KMOD_CTRL)
    app = SimpleNamespace(chat_entry=None, estado_painel=EstadoPainel(menu_ia=True), pergunta_troca=None)
    evento = pygame.event.Event(pygame.KEYDOWN, key=pygame.K_i, mod=pygame.KMOD_CTRL)
    OfficeApp._handle_pygame_event(app, evento)
    assert app.estado_painel.aba == "ia" and app.estado_painel.menu_ia is False


def test_eventos_de_ia_viram_toast_e_pergunta():
    from escritorio.orquestrador.events import OfficeEvent

    toasts: list[tuple] = []
    app = SimpleNamespace(event_queue=queue.Queue(), pergunta_troca=None,
                          _toast=lambda msg, tom="info", seconds=6.0: toasts.append((msg, tom)))
    app.event_queue.put(OfficeEvent("ia_troca", {"texto": "IA trocada: Groq → Ollama (caiu)"}))
    app.event_queue.put(OfficeEvent("ia_aviso", {"texto": "Agora uso só Ollama.", "tom": "ok"}))
    app.event_queue.put(OfficeEvent("ia_pergunta_troca", dict(PERGUNTA_EXEMPLO)))
    OfficeApp._consume_events(app)
    assert toasts == [("IA trocada: Groq → Ollama (caiu)", "warn"), ("Agora uso só Ollama.", "ok")]
    assert app.pergunta_troca["para"] == "ollama"


def test_tema_tem_regioes_novas():
    # O Quadro registra a região de cada texto; os testes de layout dependem disso.
    _, q = renderizar(snapshot_exemplo(), menu_ia=True, pergunta=PERGUNTA_EXEMPLO)
    regioes = {reg for reg, _, _ in q.textos}
    assert {"menu_ia", "pergunta"} <= regioes
    assert isinstance(q, tema.Quadro)
