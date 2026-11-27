"""FASE F — Telegram e Discord com assistente de conexão.

Toda chamada HTTP usa httpx.MockTransport: nenhum teste fala com o Telegram ou o Discord de verdade.
"""

from __future__ import annotations

import asyncio
import json
import os
import queue
from datetime import datetime
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import httpx
import pygame
import pytest

from escritorio.orquestrador.messenger import (
    MAX_TENTATIVAS,
    TEXTO_TESTE,
    EnvioFalhou,
    MessageError,
    MessageStore,
    MessengerService,
    load_messenger_config,
    tem_dado_pessoal,
)
from escritorio.ui.app import OfficeApp
from escritorio.ui.dashboard import SECOES_MSG, EstadoPainel, hora_somada, status_canal
from escritorio.ui.prints import messenger_exemplo, renderizar, snapshot_exemplo

TOKEN = "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZabcdef"
WEBHOOK = "https://discord.com/api/webhooks/123456/abcDEF-ghi"


@pytest.fixture(autouse=True, scope="module")
def _pygame():
    pygame.init()
    yield


class Relogio:
    def __init__(self, t: float = 1_000_000.0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def _servico(repository, tmp_path, respostas, *, chat="555", webhook="", relogio=None):
    """Mensageiro com respostas HTTP roteiradas. ``respostas``: lista de (status, json) ou função."""
    pedidos: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        pedidos.append(request)
        if callable(respostas):
            return respostas(request)
        status, corpo, *cab = respostas[min(len(pedidos) - 1, len(respostas) - 1)]
        return httpx.Response(status, json=corpo, headers=cab[0] if cab else None)

    servico = MessengerService(repository, MessageStore(tmp_path / "fila.json"), telegram_token=TOKEN,
                               telegram_chat_id=chat, discord_webhook=webhook,
                               transport=httpx.MockTransport(handler), relogio=relogio or Relogio())
    return servico, pedidos


def _marcar(servico, *tipos):
    for tipo in tipos:
        servico.marcar_tipo(tipo, True)


OK_TG = (200, {"ok": True, "result": {"message_id": 7}})


# ===================================================================== Telegram

def test_detectar_chat_lista_nome_e_id(repository, tmp_path):
    updates = {"ok": True, "result": [
        {"update_id": 1, "message": {"chat": {"id": 555, "type": "private", "first_name": "Ana", "last_name": "S"}}},
        {"update_id": 2, "message": {"chat": {"id": 555, "type": "private", "first_name": "Ana", "last_name": "S"}}},
        {"update_id": 3, "channel_post": {"chat": {"id": -100123, "type": "channel", "title": "Ofertas"}}},
        {"update_id": 4, "edited_message": "lixo"},
    ]}
    servico, pedidos = _servico(repository, tmp_path, [(200, updates)], chat="")
    chats = asyncio.run(servico.detectar_chats())
    assert chats == [{"id": "555", "nome": "Ana S", "tipo": "private"},
                     {"id": "-100123", "nome": "Ofertas", "tipo": "channel"}]
    assert pedidos[0].url.path.endswith("/getUpdates")
    assert servico.status()["chats_detectados"] == chats


def test_escolher_chat_salva_no_banco_e_vale_na_proxima_abertura(repository, tmp_path):
    servico, _ = _servico(repository, tmp_path, [OK_TG], chat="")
    servico.escolher_chat("555")
    assert servico.telegram_chat_id == "555"
    with pytest.raises(MessageError):
        servico.escolher_chat("abc")
    recarregado = load_messenger_config(repository, MessageStore(tmp_path / "f2.json"))
    assert recarregado.telegram_chat_id == "555"


def test_envio_de_teste_ok_e_status_real(repository, tmp_path):
    relogio = Relogio(datetime(2026, 11, 26, 14, 32).timestamp())
    servico, pedidos = _servico(repository, tmp_path, [OK_TG], relogio=relogio)
    asyncio.run(servico.enviar_teste("telegram"))
    corpo = json.loads(pedidos[0].content)
    assert pedidos[0].url.path.endswith("/sendMessage")
    assert corpo["text"] == TEXTO_TESTE and corpo["chat_id"] == "555"
    canal = next(c for c in servico.status()["channels"] if c["channel"] == "TELEGRAM")
    assert status_canal(canal) == ("Conectado · último envio 14:32", "sucesso")


@pytest.mark.parametrize("status,corpo,esperado", [
    (401, {"ok": False, "error_code": 401, "description": "Unauthorized"}, "token inválido (401)"),
    (400, {"ok": False, "error_code": 400, "description": "Bad Request: chat not found"}, "chat não encontrado (400)"),
])
def test_erros_do_telegram_com_motivo_exato(repository, tmp_path, status, corpo, esperado):
    servico, _ = _servico(repository, tmp_path, [(status, corpo)])
    with pytest.raises(EnvioFalhou, match=esperado.replace("(", r"\(").replace(")", r"\)")):
        asyncio.run(servico.enviar_teste("telegram"))
    canal = next(c for c in servico.status()["channels"] if c["channel"] == "TELEGRAM")
    assert status_canal(canal) == (f"Erro: {esperado}", "erro")


def test_401_na_fila_vira_falha_sem_insistir(repository, tmp_path):
    servico, pedidos = _servico(repository, tmp_path, [(401, {"ok": False, "description": "Unauthorized"})])
    servico.queue("oi", channel="TELEGRAM")
    resultado = asyncio.run(servico.flush())
    assert resultado["failed"] == 1 and resultado["retry"] == 0
    msg = servico.store.all()[0]
    assert msg.state == "FALHOU" and msg.error == "token inválido (401)"
    asyncio.run(servico.flush())
    assert len(pedidos) == 1  # erro permanente não é repetido sozinho


def test_429_do_telegram_respeita_retry_after(repository, tmp_path):
    relogio = Relogio()
    limite = (429, {"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 30",
                    "parameters": {"retry_after": 30}})
    servico, pedidos = _servico(repository, tmp_path, [limite, OK_TG], relogio=relogio)
    servico.queue("oferta nova", channel="TELEGRAM")

    primeiro = asyncio.run(servico.flush())
    msg = servico.store.all()[0]
    assert primeiro["retry"] == 1 and msg.state == "PENDENTE"
    assert msg.next_try == relogio.t + 30
    assert msg.error == "limite do Telegram (429), nova tentativa em 30 s"  # motivo visível na fila

    relogio.t += 10
    asyncio.run(servico.flush())
    assert len(pedidos) == 1  # ainda dentro do retry_after: nem tenta

    relogio.t += 25
    final = asyncio.run(servico.flush())
    assert final["sent"] == 1 and servico.store.all()[0].state == "ENVIADA" and len(pedidos) == 2


def test_erro_temporario_espera_cada_vez_mais_e_desiste(repository, tmp_path):
    relogio = Relogio()
    servico, pedidos = _servico(repository, tmp_path, [(502, {"ok": False})], relogio=relogio)
    servico.queue("x", channel="TELEGRAM")
    esperas = []
    for _ in range(MAX_TENTATIVAS):
        asyncio.run(servico.flush())
        msg = servico.store.all()[0]
        if msg.state == "PENDENTE":
            esperas.append(msg.next_try - relogio.t)
            relogio.t = msg.next_try
    assert esperas == [5.0, 10.0, 20.0, 40.0]
    assert servico.store.all()[0].state == "FALHOU" and len(pedidos) == MAX_TENTATIVAS
    assert servico.retry_failed() == 1
    msg = servico.store.all()[0]
    assert msg.state == "PENDENTE" and msg.attempts == 0 and msg.next_try is None


def test_sem_internet_vira_motivo_legivel(repository, tmp_path):
    def cai(request):
        raise httpx.ConnectError("sem rede", request=request)

    servico, _ = _servico(repository, tmp_path, cai)
    with pytest.raises(EnvioFalhou, match="sem conexão com o Telegram"):
        asyncio.run(servico.enviar_teste("telegram"))


# ===================================================================== Discord

def test_discord_ok_429_e_404(repository, tmp_path):
    relogio = Relogio()
    respostas = [(429, {"message": "You are being rate limited.", "retry_after": 1.5, "global": False}),
                 (204, None), (404, {"message": "Unknown Webhook", "code": 10015})]

    def handler(request):
        i = handler.n
        handler.n += 1
        status, corpo = respostas[i]
        return httpx.Response(status, json=corpo) if corpo is not None else httpx.Response(status)

    handler.n = 0
    servico, pedidos = _servico(repository, tmp_path, handler, chat="", webhook=WEBHOOK, relogio=relogio)
    servico.queue("oi discord", channel="DISCORD")
    asyncio.run(servico.flush())
    msg = servico.store.all()[0]
    assert msg.next_try == relogio.t + 1.5 and "429" in msg.error
    relogio.t += 2
    assert asyncio.run(servico.flush())["sent"] == 1
    assert json.loads(pedidos[1].content) == {"content": "oi discord"}
    with pytest.raises(EnvioFalhou, match=r"webhook inválido ou apagado \(404\)"):
        asyncio.run(servico.enviar_teste("discord"))


# ===================================================================== o que é enviado

def test_nada_e_enviado_quando_o_tipo_esta_desmarcado(repository, tmp_path):
    servico, pedidos = _servico(repository, tmp_path, [OK_TG])
    assert servico.prefs()["tipos"] == dict.fromkeys(servico.prefs()["tipos"], False)  # padrão: tudo desligado
    assert servico.notificar("oferta_validada", "Oferta validada: X · score 80") == []
    asyncio.run(servico.flush())
    assert pedidos == [] and servico.store.all() == []


def test_tipo_marcado_entra_na_fila_e_sai(repository, tmp_path):
    servico, pedidos = _servico(repository, tmp_path, [OK_TG, (204, None)], webhook=WEBHOOK)
    _marcar(servico, "oferta_validada")
    fila = servico.notificar("oferta_validada", "Oferta validada: Mentoria · score 87 (SIMULADA)")
    assert sorted(m.channel for m in fila) == ["DISCORD", "TELEGRAM"]
    assert asyncio.run(servico.flush())["sent"] == 2 and len(pedidos) == 2


def test_dado_pessoal_nunca_sai(repository, tmp_path):
    servico, pedidos = _servico(repository, tmp_path, [OK_TG])
    _marcar(servico, "precisa_de_voce")
    servico.notificar("precisa_de_voce", "Lead novo: joao@exemplo.com")
    asyncio.run(servico.flush())
    assert pedidos == []
    msg = servico.store.all()[0]
    assert msg.state == "BLOQUEADA" and "dado pessoal" in msg.error


def test_aviso_de_oferta_nao_e_confundido_com_dado_pessoal():
    assert not tem_dado_pessoal("Oferta validada: Mentoria carreira · score 87 (SIMULADA)")
    assert not tem_dado_pessoal("Resumo do dia\nCaixa disponível: R$ 200,00")
    assert tem_dado_pessoal("cpf 123.456.789-09") and tem_dado_pessoal("ligue (11) 98765-4321")


def test_precisa_de_voce_nao_vira_rajada(repository, tmp_path):
    relogio = Relogio()
    servico, _ = _servico(repository, tmp_path, [OK_TG], relogio=relogio)
    _marcar(servico, "precisa_de_voce")
    assert len(servico.notificar("precisa_de_voce", "1 agente aguardando")) == 1
    relogio.t += 60
    assert servico.notificar("precisa_de_voce", "2 agentes aguardando") == []
    relogio.t += 1800
    assert len(servico.notificar("precisa_de_voce", "3 agentes aguardando")) == 1


def test_preferencias_persistem_e_hora_valida(repository, tmp_path):
    servico, _ = _servico(repository, tmp_path, [OK_TG])
    servico.marcar_tipo("resumo_diario", True)
    servico.definir_hora_resumo("07:30")
    with pytest.raises(MessageError):
        servico.definir_hora_resumo("25:00")
    with pytest.raises(MessageError):
        servico.marcar_tipo("spam", True)
    outro = MessengerService(repository, MessageStore(tmp_path / "x.json"))
    assert outro.prefs()["tipos"]["resumo_diario"] is True and outro.prefs()["hora_resumo"] == "07:30"
    assert hora_somada("23:45", 30) == "00:15" and hora_somada("00:10", -30) == "23:40"


# ===================================================================== orquestrador

def _orquestrador(repository, temp_settings, servico):
    from escritorio.orquestrador.orchestrator import OfficeOrchestrator

    events: queue.Queue = queue.Queue()
    orq = OfficeOrchestrator(repository, temp_settings, events)
    orq._messenger = servico
    return orq, events


def _eventos(events):
    saida = []
    while not events.empty():
        saida.append(events.get_nowait())
    return saida


def test_comandos_do_assistente_viram_aviso(repository, temp_settings, tmp_path):
    servico, _ = _servico(repository, tmp_path, [(401, {"ok": False, "description": "Unauthorized"})])
    orq, events = _orquestrador(repository, temp_settings, servico)
    asyncio.run(orq._handle_mensageiro("msg_teste", "telegram"))
    aviso = [e for e in _eventos(events) if e.type == "aviso"][-1]
    assert aviso.data["tom"] == "error" and "token inválido (401)" in aviso.data["texto"]
    asyncio.run(orq._handle_mensageiro("msg_tipo", {"tipo": "troca_ia", "marcado": True}))
    assert servico.prefs()["tipos"]["troca_ia"] is True
    with pytest.raises(ValueError):
        orq.mensageiro("msg_apagar", None)


def test_oferta_pronta_e_troca_de_ia_notificam_so_se_marcado(repository, temp_settings, tmp_path):
    servico, _ = _servico(repository, tmp_path, [OK_TG])
    orq, _ = _orquestrador(repository, temp_settings, servico)
    orq._emit_pipeline("oferta_pronta", {"nome": "Mentoria [SIMULADO]", "score": 88, "simulada": True})
    assert servico.store.all() == []
    _marcar(servico, "oferta_validada", "troca_ia")
    orq._emit_pipeline("oferta_pronta", {"nome": "Mentoria [SIMULADO]", "score": 88, "simulada": True,
                                         "veredito": "Vale testar."})
    orq._ao_trocar_ia("groq", "ollama", "caiu", "IA trocada: Groq → Ollama (caiu)")
    textos = [m.content for m in servico.store.all()]
    assert "IA trocada: Groq → Ollama (caiu)" in textos
    oferta = next(t for t in textos if t.startswith("Oferta validada"))
    assert oferta == "Oferta validada: Mentoria · score 88 (SIMULADA)\nVerificador: Vale testar."


def test_precisa_de_voce_dispara_na_transicao(repository, temp_settings, tmp_path):
    servico, _ = _servico(repository, tmp_path, [OK_TG])
    _marcar(servico, "precisa_de_voce")
    orq, _ = _orquestrador(repository, temp_settings, servico)
    livre = [{"status": "TRABALHANDO", "paused": False}]
    esperando = [{"status": "ESPERANDO APROVAÇÃO", "paused": False}]
    orq._contar_e_avisar(livre)
    assert servico.store.all() == []
    orq._contar_e_avisar(esperando)
    orq._contar_e_avisar(esperando)  # continua esperando: não repete
    assert [m.content for m in servico.store.all()] == ["1 agente(s) aguardando sua aprovação no escritório."]


def test_resumo_diario_uma_vez_depois_da_hora(repository, temp_settings, tmp_path):
    servico, _ = _servico(repository, tmp_path, [OK_TG])
    _marcar(servico, "resumo_diario")
    servico.definir_hora_resumo("20:00")
    orq, _ = _orquestrador(repository, temp_settings, servico)
    orq._talvez_resumo_diario(datetime(2026, 11, 26, 19, 59))
    assert servico.store.all() == []
    orq._talvez_resumo_diario(datetime(2026, 11, 26, 20, 1))
    orq._talvez_resumo_diario(datetime(2026, 11, 26, 22, 0))
    msgs = servico.store.all()
    assert len(msgs) == 1 and msgs[0].content.startswith("Resumo do dia")
    orq._talvez_resumo_diario(datetime(2026, 11, 27, 20, 0))
    assert len(servico.store.all()) == 2


# ===================================================================== interface

def _fake_app(q, **extra):
    chamadas: list = []
    toasts: list = []
    orq = SimpleNamespace(mensageiro=lambda c, p=None: chamadas.append((c, p)),
                          flush_messages=lambda: chamadas.append(("flush", None)))
    return SimpleNamespace(quadro=q, estado_painel=EstadoPainel(aba="mensageiro", **extra), orchestrator=orq,
                           chat_entry=None, pergunta_troca=None, messages=[],
                           _toast=lambda *a, **k: toasts.append(a[0]), chamadas=chamadas, toasts=toasts)


def _snap():
    snap = snapshot_exemplo()
    snap["messenger"] = messenger_exemplo()
    return snap


def test_assistente_telegram_detectar_e_usar_chat():
    _, q = renderizar(_snap(), aba="mensageiro", msg_secao="telegram")
    app = _fake_app(q)
    detectar = next(c for c in q.clicaveis if c.acao == "msg" and c.dado == ("msg_detectar", None))
    OfficeApp._clique_no_painel(app, detectar.rect.center)
    usar = next(c for c in q.clicaveis if c.acao == "msg" and c.dado == ("msg_escolher_chat", "123456789"))
    OfficeApp._clique_no_painel(app, usar.rect.center)
    assert app.chamadas == [("msg_detectar", None), ("msg_escolher_chat", "123456789")]
    # Sem chat escolhido, "Enviar teste" fica desligado (sem clicável).
    assert not any(c.acao == "msg" and c.dado == ("msg_teste", "telegram") for c in q.clicaveis)
    textos = [t for reg, _, t in q.textos if reg == "painel"]
    assert "Reinicie o escritório para aplicar a nova chave." in textos
    assert "Token encontrado · falta escolher o chat" in textos


def test_copiar_comando(monkeypatch):
    import escritorio.ui.app as modulo

    copiados: list[str] = []
    monkeypatch.setattr(modulo, "copiar_texto", lambda t: copiados.append(t) or True)
    _, q = renderizar(_snap(), aba="mensageiro", msg_secao="telegram")
    app = _fake_app(q)
    botao = next(c for c in q.clicaveis if c.acao == "copiar")
    OfficeApp._clique_no_painel(app, botao.rect.center)
    assert copiados == ['setx TELEGRAM_BOT_TOKEN "SEU_TOKEN"']
    assert "reinicie" in app.toasts[-1]


def test_caixas_de_selecao_e_secoes():
    _, q = renderizar(_snap(), aba="mensageiro", msg_secao="enviar")
    app = _fake_app(q, msg_secao="enviar")
    troca = next(c for c in q.clicaveis if c.acao == "msg" and c.dado[0] == "msg_tipo"
                 and c.dado[1]["tipo"] == "troca_ia")
    OfficeApp._clique_no_painel(app, troca.rect.center)
    assert app.chamadas[-1] == ("msg_tipo", {"tipo": "troca_ia", "marcado": True})  # estava desmarcado
    mais_tarde = next(c for c in q.clicaveis if c.acao == "msg" and c.dado == ("msg_hora", "20:30"))
    OfficeApp._clique_no_painel(app, mais_tarde.rect.center)
    assert app.chamadas[-1] == ("msg_hora", "20:30")
    fila = next(c for c in q.clicaveis if c.acao == "msg_secao" and c.dado == "fila")
    OfficeApp._clique_no_painel(app, fila.rect.center)
    assert app.estado_painel.msg_secao == "fila"


def test_fila_mostra_motivo_da_falha():
    _, q = renderizar(_snap(), aba="mensageiro", msg_secao="fila")
    textos = [t for reg, _, t in q.textos if reg == "painel"]
    assert any("429" in t for t in textos) and any("404" in t for t in textos)
    assert not any("✅" in t for t in textos)  # fonte sem emoji: não aparece quadradinho


@pytest.mark.parametrize("secao", [chave for chave, _ in SECOES_MSG])
def test_mensageiro_sem_texto_sobreposto_nem_fora_do_painel(secao):
    from escritorio.testes.test_layout import _sobreposicoes
    from escritorio.ui import tema

    for snap in (_snap(), snapshot_exemplo()):
        _, q = renderizar(snap, aba="mensageiro", msg_secao=secao)
        assert _sobreposicoes(q, ("painel",)) == []
        for reg, rect, texto in q.textos:
            if reg == "painel":
                assert rect.left >= tema.PAINEL_X and rect.right <= tema.LARGURA and rect.bottom <= tema.ALTURA, texto
