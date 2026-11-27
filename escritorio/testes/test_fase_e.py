"""FASE E — contador "1ª oferta em": previsão, atraso, aviso de fonte e conclusão.

Sem rede: IA falsa ou ausente; relógio controlado onde importa.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import queue
import time
from types import SimpleNamespace

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")

import pygame
import pytest

from escritorio.ia.provedores.base import RespostaIA
from escritorio.orquestrador.offers import OfferCollector
from escritorio.orquestrador.pipeline_auto import PipelineAutomatico, aviso_fonte, veredito_honesto
from escritorio.orquestrador.previsao import (
    PREVISAO_PADRAO_S,
    RodadaPipeline,
    estimar_etapa,
    estimar_rodada,
    media_movel,
    mmss,
    montar_contador,
)
from escritorio.ui.app import OfficeApp
from escritorio.ui.dashboard import EstadoPainel, rect_contador_topo, texto_contador
from escritorio.ui.prints import AGORA_EXEMPLO, contador_exemplo, renderizar, snapshot_exemplo


@pytest.fixture(autouse=True, scope="module")
def _pygame():
    pygame.init()
    yield


# ===================================================================== previsão

def test_previsao_sem_historico_usa_padrao_do_settings():
    segundos, origem = estimar_etapa("coleta", [], {"coleta": 42.0})
    assert (segundos, origem) == (42.0, "padrão")
    assert estimar_etapa("score", [])[0] == PREVISAO_PADRAO_S["score"]


def test_previsao_da_ia_sem_historico_usa_latencia_do_provedor():
    assert estimar_etapa("analise_ia", [], latencia_ia_ms=3500) == (3.5, "latência da IA")
    assert estimar_etapa("analise_ia", [])[1] == "padrão"


def test_previsao_com_historico_usa_media_das_ultimas_10():
    historico = [100.0, 100.0] + [10.0] * 10  # as duas antigas saem da janela
    assert media_movel(historico) == 10.0
    assert estimar_etapa("coleta", historico, {"coleta": 999}) == (10.0, "histórico")
    rodada = estimar_rodada({"coleta": historico}, {"filtragem": 7.0})
    assert rodada["coleta"] == 10.0 and rodada["filtragem"] == 7.0


def test_historico_no_banco(repository):
    for i in range(12):
        repository.registrar_duracao_etapa("coleta", float(i))
    repository.registrar_duracao_etapa("coleta", 500.0, sucesso=False)  # falha não entra na média
    historico = repository.historico_etapas()
    assert historico["coleta"] == [float(i) for i in range(2, 12)]


def test_mmss():
    assert mmss(522) == "08:42" and mmss(-5) == "00:00" and mmss(3725) == "1:02:05"


# ===================================================================== atraso

def _rodada_validando(ha_quanto: float, agora: float = 1000.0) -> RodadaPipeline:
    rodada = RodadaPipeline({"coleta": 130, "filtragem": 20, "validacao": 90, "score": 40, "analise_ia": 25},
                            inicio=agora - 300)
    rodada.iniciar("coleta", agora - 300)
    rodada.concluir("coleta", agora - 200)
    rodada.iniciar("filtragem", agora - 200)
    rodada.concluir("filtragem", agora - 190)
    rodada.iniciar("validacao", agora - ha_quanto)
    return rodada


def test_restante_soma_o_que_falta():
    rodada = _rodada_validando(30)
    assert rodada.restante_s(1000.0) == pytest.approx(60 + 40 + 25)
    assert rodada.atraso_s(1000.0) == 0


def test_atraso_detectado_com_motivo():
    rodada = _rodada_validando(170)
    rodada.motivo("validacao", "Meta Ads respondeu 429, nova tentativa em 30 s")
    assert rodada.atraso_s(1000.0) == pytest.approx(80)
    linha = {e["id"]: e for e in rodada.linha_do_tempo(1000.0)}
    assert linha["coleta"]["estado"] == "feita" and linha["coleta"]["texto"] == "01:40"
    assert linha["validacao"]["texto"] == "atrasada +01:20"
    assert "429" in linha["validacao"]["motivo"]
    assert linha["score"]["texto"] == "~00:40"
    contador = montar_contador(rodada, agora=1000.0, primeira_pronta=False, pausado=False,
                               proxima_rodada_em=None, aviso_fonte=None)
    assert contador["atraso_s"] == pytest.approx(80) and "429" in contador["motivo"]


def test_estouro_pequeno_nao_e_atraso():
    assert _rodada_validando(91).atraso_s(1000.0) == 0


def test_contador_pausado_e_entre_rodadas():
    rodada = _rodada_validando(10)
    pausado = montar_contador(rodada, agora=1000.0, primeira_pronta=False, pausado=True,
                              proxima_rodada_em=None, aviso_fonte=None)
    assert pausado["estado"] == "pausado" and pausado["fim_ts"] is None
    rodada.concluida = True
    proxima = montar_contador(rodada, agora=1000.0, primeira_pronta=True, pausado=False,
                              proxima_rodada_em=2000.0, aviso_fonte=None)
    assert proxima["rotulo"] == "Próxima oferta em"
    assert proxima["fim_ts"] == pytest.approx(2000.0 + 130 + 20 + 90 + 40 + 25)


# ===================================================================== aviso de fonte

def test_sem_fonte_real_mostra_aviso(temp_settings):
    sem = dataclasses.replace(temp_settings, meta_access_token="", hotmart_client_id="", hotmart_client_secret="",
                              coletores_publicos_habilitados=False)
    assert aviso_fonte(sem) == "Sem fonte real: a 1ª oferta será SIMULADA"
    com_meta = dataclasses.replace(sem, meta_access_token="x")
    texto = aviso_fonte(com_meta)
    assert "Meta Ads" in texto and "SIMULADA" in texto  # honesto: Meta ainda não vira oferta


def test_aviso_aparece_na_linha_do_tempo_com_botao():
    _, q = renderizar(linha_tempo=True)
    textos = [t for reg, _, t in q.textos if reg == "linha_tempo"]
    assert "Sem fonte real: a 1ª oferta será SIMULADA" in textos
    assert any(c.acao == "fontes" for c in q.clicaveis)


# ===================================================================== rodada completa

class FakeCarteira:
    def __init__(self, texto: str) -> None:
        self.texto = texto
        self.ultimo_provedor = None
        self.chamadas = 0

    async def alternativa_disponivel(self, excluir=None):
        return "ollama"

    async def obter_estado_provedor(self, pid):
        return SimpleNamespace(latencia_media_ms=4000.0)

    async def escolher_e_executar(self, mensagens, **kw):
        self.chamadas += 1
        return RespostaIA(texto=json.dumps({"veredito": self.texto}), provedor="ollama", modelo="m",
                          latencia_ms=10, tokens_entrada=1, tokens_saida=1, custo_unidades=0)


def _pipeline(repository, settings, carteira=None):
    eventos: list[tuple[str, dict]] = []
    pipe = PipelineAutomatico(repository, OfferCollector(repository), settings,
                              lambda tipo, dados: eventos.append((tipo, dados)), carteira=lambda: carteira)
    return pipe, eventos


def test_conclusao_dispara_evento_e_grava_duracoes(repository, temp_settings):
    pipe, eventos = _pipeline(repository, temp_settings)
    oferta = asyncio.run(pipe.executar_rodada())
    assert oferta is not None and oferta["score"] >= 70 and oferta["primeira"] is True
    prontas = [d for t, d in eventos if t == "oferta_pronta"]
    assert prontas == [oferta]
    assert any(t == "entrega" and d["de"] == "minerador" for t, d in eventos)
    # Sem IA: a etapa é pulada com motivo, e o contador vira "Próxima oferta em".
    ia = pipe.rodada.etapa("analise_ia")
    assert ia.estado == "pulada" and "sem IA" in ia.motivo
    historico = repository.historico_etapas()
    assert {"coleta", "filtragem", "validacao", "score"} <= set(historico)
    assert "analise_ia" not in historico  # pulada não conta como medição
    # A próxima rodada já fica agendada quando a oferta sai (o contador não pisca "Preparando…").
    contador = pipe.contador()
    assert contador["estado"] == "aguardando" and contador["rotulo"] == "Próxima oferta em"
    assert contador["fim_ts"] > time.time() + temp_settings.rodada_intervalo_min * 60 - 5
    assert contador["fim_ts"] < time.time() + temp_settings.rodada_intervalo_max * 60 + 120  # minutos, não 1 hora

    segunda = asyncio.run(pipe.executar_rodada())
    assert segunda is not None and segunda["primeira"] is False
    assert segunda["id"] != oferta["id"]  # rodada nova = ofertas novas, não as mesmas de novo


def test_veredito_honesto_da_ia_vira_entrega(repository, temp_settings):
    carteira = FakeCarteira("Vale testar: programa de afiliado ativo e público claro.")
    pipe, eventos = _pipeline(repository, temp_settings, carteira)
    oferta = asyncio.run(pipe.executar_rodada())
    assert carteira.chamadas == 1
    assert oferta["veredito"].startswith("Vale testar")
    assert ("entrega", {"de": "verificador", "para": "diretor", "texto": oferta["veredito"]}) in eventos
    assert pipe.rodada.etapa("analise_ia").estado == "feita"
    assert "analise_ia" in repository.historico_etapas()


def test_veredito_com_numero_inventado_e_descartado(repository, temp_settings):
    pipe, eventos = _pipeline(repository, temp_settings, FakeCarteira("ROAS 9,7 garantido, escala já."))
    oferta = asyncio.run(pipe.executar_rodada())
    assert oferta["veredito"] == ""
    ia = pipe.rodada.etapa("analise_ia")
    assert ia.estado == "erro" and "número" in ia.motivo
    assert not any(t == "entrega" and d["de"] == "verificador" for t, d in eventos)


def test_veredito_honesto_aceita_numeros_dos_dados():
    oferta = {"score": 87, "commission": 59.1, "reasons": ["comissão 30.0% (+30)"]}
    assert veredito_honesto("Score 87 e comissão de 30.0%: vale testar.", oferta)
    assert not veredito_honesto("Score 95, vale testar.", oferta)


def test_pipeline_pausado_nao_roda(repository, temp_settings):
    pipe, _ = _pipeline(repository, temp_settings)
    pipe.pausado = lambda: True

    async def cenario():
        tarefa = asyncio.create_task(pipe.loop())
        await asyncio.sleep(0.2)
        tarefa.cancel()
        await asyncio.gather(tarefa, return_exceptions=True)

    asyncio.run(cenario())
    assert pipe.rodadas == 0
    assert pipe.contador()["estado"] == "pausado"


def test_tempo_pausado_nao_conta_para_a_proxima(repository, temp_settings, monkeypatch):
    from escritorio.orquestrador import pipeline_auto

    relogio = {"t": 1000.0}
    pausa = {"on": True}
    pipe, _ = _pipeline(repository, temp_settings)
    pipe.relogio = lambda: relogio["t"]
    pipe.pausado = lambda: pausa["on"]
    pipe.proxima_rodada_em = 1060.0

    async def dormir_falso(_segundos):
        relogio["t"] += 30  # cada volta = 30 s pausado
        if relogio["t"] >= 1090:
            pausa["on"] = False
            pipe.acordar()  # encerra a espera assim que a pausa acaba (sem esperar tempo real)

    monkeypatch.setattr(pipeline_auto.asyncio, "sleep", dormir_falso)
    asyncio.run(pipe._esperar_proxima())
    assert pipe.proxima_rodada_em == pytest.approx(1060.0 + 90)  # empurrada pelos 90 s de pausa


# ===================================================================== interface

@pytest.mark.parametrize("contador,esperado", [
    (None, "Preparando a 1ª análise…"),
    ({"estado": "pausado"}, "Pausado"),
    ({"estado": "andamento", "fim_ts": 1522.0, "rotulo": "1ª oferta em", "atraso_s": 0}, "1ª oferta em 08:42"),
    ({"estado": "aguardando", "fim_ts": 1065.0, "rotulo": "Próxima oferta em", "atraso_s": 0},
     "Próxima oferta em 01:05"),
])
def test_texto_do_contador(contador, esperado):
    assert texto_contador(contador, 1000.0)[0] == esperado


def test_contador_atrasado_fica_amarelo():
    principal, cor, extra = texto_contador(contador_exemplo(atrasado=True), AGORA_EXEMPLO)
    assert cor == "alerta" and extra == "atrasada +01:20"


def test_contador_no_topo_nao_encosta_no_chip_de_ia():
    _, q = renderizar(snapshot_exemplo())
    contador = next(c for c in q.clicaveis if c.acao == "contador").rect
    chip = next(c for c in q.clicaveis if c.acao == "menu_ia").rect
    assert contador.right < chip.x
    textos = [t for reg, _, t in q.textos if reg == "topo"]
    assert any(t.startswith("1ª oferta em") for t in textos)


def _fake_app(q, **extra):
    toasts: list = []
    return SimpleNamespace(quadro=q, estado_painel=EstadoPainel(**extra), orchestrator=None, chat_entry=None,
                           pergunta_troca=None, messages=[], _toast=lambda *a, **k: toasts.append(a), toasts=toasts)


def test_clicar_no_contador_abre_e_configurar_fontes_explica_no_chat():
    _, q = renderizar(snapshot_exemplo())
    app = _fake_app(q)
    alvo = next(c for c in q.clicaveis if c.acao == "contador")
    OfficeApp._clique_no_painel(app, alvo.rect.center)
    assert app.estado_painel.linha_tempo is True

    _, q = renderizar(snapshot_exemplo(), linha_tempo=True)
    app.quadro = q
    botao = next(c for c in q.clicaveis if c.acao == "fontes")
    OfficeApp._clique_no_painel(app, botao.rect.center)
    assert app.estado_painel.linha_tempo is False
    assert "META_ACCESS_TOKEN" in app.messages[-1]["content"] and app.messages[-1]["local"]


def test_clique_fora_fecha_a_linha_do_tempo():
    _, q = renderizar(snapshot_exemplo(), linha_tempo=True)
    app = _fake_app(q, linha_tempo=True)
    aba = next(c for c in q.clicaveis if c.acao == "aba" and c.dado == "ofertas")
    assert OfficeApp._clique_no_painel(app, aba.rect.center) is True
    assert app.estado_painel.linha_tempo is False and app.estado_painel.aba == "visao"


@pytest.mark.parametrize("atrasado", [False, True])
def test_linha_do_tempo_sem_sobreposicao_e_dentro_da_caixa(atrasado):
    from escritorio.testes.test_layout import _sobreposicoes
    from escritorio.ui.dashboard import rect_linha_tempo

    snap = snapshot_exemplo()
    snap["contador"] = contador_exemplo(atrasado=atrasado)
    _, q = renderizar(snap, linha_tempo=True)
    assert _sobreposicoes(q, ("linha_tempo",)) == []
    assert _sobreposicoes(q, ("topo",)) == []
    caixa = rect_linha_tempo(snap["contador"], rect_contador_topo(snap))
    for reg, rect, texto in q.textos:
        if reg == "linha_tempo":
            assert caixa.contains(rect), texto


def test_oferta_pronta_vira_toast():
    from escritorio.orquestrador.events import OfficeEvent

    toasts: list = []
    app = SimpleNamespace(event_queue=queue.Queue(), _toast=lambda msg, tom="info", seconds=6.0: toasts.append(msg))
    app.event_queue.put(OfficeEvent("oferta_pronta", {"nome": "Mentoria carreira [SIMULADO]", "score": 87,
                                                      "primeira": True, "simulada": True}))
    app.event_queue.put(OfficeEvent("oferta_pronta", {"nome": "App X", "score": 75, "primeira": False, "simulada": False, "fonte": "Meta Ads"}))
    OfficeApp._consume_events(app)
    assert toasts == ["Primeira oferta pronta: Mentoria carreira · score 87 · simulada",
                      "Nova oferta pronta: App X · score 75 · real · Meta Ads"]


# ===================================================================== integração

def test_orquestrador_real_entrega_a_primeira_oferta(repository, temp_settings, monkeypatch):
    from escritorio.ia.client import OllamaClient
    from escritorio.orquestrador.orchestrator import OfficeOrchestrator

    async def sem_modelos(self):
        return []

    monkeypatch.setattr(OllamaClient, "list_models", sem_modelos)
    settings = dataclasses.replace(temp_settings, agentes_reais_habilitados=False)
    events: queue.Queue = queue.Queue()
    orq = OfficeOrchestrator(repository, settings, events)
    assert orq.start(timeout=5)
    try:
        pronta, contador = None, None
        limite = time.monotonic() + 8
        while time.monotonic() < limite and (pronta is None or contador is None):
            try:
                evento = events.get(timeout=0.1)
            except queue.Empty:
                continue
            if evento.type == "oferta_pronta":
                pronta = evento.data
            if evento.type == "snapshot" and pronta is not None and evento.data.get("contador"):
                contador = evento.data["contador"]
        assert pronta is not None and pronta["primeira"] is True
        assert contador["rotulo"] == "Próxima oferta em" and contador["fim_ts"] > time.time()
        assert contador["aviso_fonte"]
    finally:
        orq.stop()


# ===================================================================== Ollama com schema próprio (bug achado na app real)

def _ollama_com(conteudos: list[str]):
    import httpx

    from escritorio.ia.provedores import OllamaProvedor

    pedidos: list[dict] = []

    def handler(request):
        pedidos.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": conteudos[min(len(pedidos) - 1, len(conteudos) - 1)]}})

    return OllamaProvedor(transport=httpx.MockTransport(handler), selected_model="qwen3:4b-instruct"), pedidos


def test_ollama_respeita_schema_que_nao_e_do_diretor():
    from escritorio.orquestrador.pipeline_auto import SCHEMA_VEREDITO

    provedor, pedidos = _ollama_com(['{"veredito": "Vale testar."}'])
    resposta = asyncio.run(provedor.responder([{"role": "user", "content": "x"}], sistema="s", max_tokens=50,
                                              json_schema=SCHEMA_VEREDITO))
    assert json.loads(resposta.texto) == {"veredito": "Vale testar."}
    assert pedidos[0]["format"] == SCHEMA_VEREDITO


def test_ollama_schema_proprio_tenta_de_novo_quando_falta_campo():
    from escritorio.ia.provedores.base import ProvedorIndisponivel
    from escritorio.orquestrador.pipeline_auto import SCHEMA_VEREDITO

    provedor, pedidos = _ollama_com(['{"outra": 1}', '{"veredito": "ok"}'])
    resposta = asyncio.run(provedor.responder([], sistema="s", max_tokens=50, json_schema=SCHEMA_VEREDITO))
    assert json.loads(resposta.texto)["veredito"] == "ok" and len(pedidos) == 2

    ruim, _ = _ollama_com(['{"outra": 1}'])
    with pytest.raises(ProvedorIndisponivel, match="faltou veredito"):
        asyncio.run(ruim.responder([], sistema="s", max_tokens=50, json_schema=SCHEMA_VEREDITO))


def test_ollama_chat_do_diretor_continua_igual():
    provedor, _ = _ollama_com(['{"resposta": "Oi", "acao": "RESPONDER", "fase": 1}'])
    schema = {"type": "object", "required": ["resposta", "acao", "fase"]}
    resposta = asyncio.run(provedor.responder([], sistema="s", max_tokens=50, json_schema=schema))
    assert json.loads(resposta.texto) == {"resposta": "Oi", "acao": "RESPONDER", "fase": 1}


def test_veredito_pode_citar_o_preco(repository, temp_settings):
    pipe, eventos = _pipeline(repository, temp_settings, None)
    asyncio.run(pipe.executar_rodada())
    melhor = next(d for t, d in eventos if t == "oferta_pronta")
    preco = next(o.price for o in OfferCollector(repository).list_offers(limit=100) if o.id == melhor["id"])
    texto = f"Vale testar por R$ {preco:.2f}".replace(".", ",")
    assert veredito_honesto(texto, {"score": melhor["score"], "price": preco})


def test_motivo_de_espera_some_quando_a_etapa_termina():
    rodada = _rodada_validando(10)
    rodada.motivo("validacao", "aguardando Ollama responder")
    rodada.concluir("validacao", 1000.0)
    assert rodada.etapa("validacao").motivo == ""
    rodada.iniciar("score", 1000.0)
    rodada.motivo("score", "aguardando")
    rodada.concluir("score", 1001.0, estado="erro", motivo="")
    assert rodada.etapa("score").motivo == "aguardando"  # em erro o motivo fica visível
