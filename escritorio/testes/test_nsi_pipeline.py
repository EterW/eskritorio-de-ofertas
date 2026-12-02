"""Testes do pipeline do agente NSI: eventos de progresso e cancelamento.

Contrato (docs/agente_nsi_ofertas.md, INTERAÇÃO):

* o pipeline roda fora da thread da interface;
* cada etapa emite evento com ``etapa``, ``status``
  (pendente | rodando | ok | erro), ``mensagem`` e ``resultado`` parcial;
* cancelamento por ``threading.Event``;
* erro volta como dado, nunca como exceção solta.
"""

from __future__ import annotations

import queue
import threading

import httpx
import pytest

from escritorio.ia.nsi_comando import ComandoNSI
from escritorio.ia.nsi_fetcher import FetcherSeguro
from escritorio.ia.nsi_schema import FichaOferta
from escritorio.orquestrador.nsi_pipeline import (
    ETAPA_COLETOR,
    ETAPA_ESTIMADOR,
    ETAPA_ORCAMENTO,
    ETAPA_RISCO,
    ETAPA_TRAFEGO,
    ETAPA_VEREDITO,
    STATUS_ERRO,
    STATUS_OK,
    STATUS_PENDENTE,
    STATUS_RODANDO,
    EventoProgresso,
    PipelineNSI,
    RunnerPipelineNSI,
)

HTML_OFERTA = """
<!doctype html>
<html>
<head>
  <title>Curso de Tráfego Pago</title>
  <meta property="og:title" content="Curso de Tráfego Pago">
  <meta name="generator" content="Kiwify">
  <meta property="product:price:amount" content="197">
</head>
<body>
  <p>de R$ 297 por R$ 197</p>
  <p>Garantia de 7 dias incondicional</p>
  <p>Ultimas 10 vagas</p>
  <p>Mais de 5.000 alunos já compraram</p>
  <p>CNPJ 12.345.678/0001-90</p>
  <p>Fale conosco: ofertas@exemplo-fake.test</p>
  <a href="/checkout">Finalizar compra</a>
  <script src="https://www.googletagmanager.com/gtag/js?id=GTM-123"></script>
  <script src="https://connect.facebook.net/en_US/fbevents.js"></script>
  <p>Resultados não são garantidos. Consulte um médico.</p>
</body>
</html>
"""


def _comando(nivel: int = 3, **kwargs) -> ComandoNSI:
    return ComandoNSI(
        url=kwargs.pop("url", "https://oferta-fake.test/curso"),
        nivel=nivel,
        observacoes=kwargs.pop("observacoes", ""),
        parametros=kwargs.pop("parametros", {}),
        **kwargs,
    )


def _fetcher(html: str = HTML_OFERTA, status: int = 200) -> FetcherSeguro:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text=html)

    return FetcherSeguro(
        transporte=httpx.MockTransport(handler),
        resolver=lambda host: ["93.184.216.34"],
    )


def _pipeline(**kwargs) -> PipelineNSI:
    return PipelineNSI(fetcher=_fetcher(), **kwargs)


def _eventos(fila: queue.Queue[EventoProgresso]) -> list[EventoProgresso]:
    eventos: list[EventoProgresso] = []
    while not fila.empty():
        eventos.append(fila.get_nowait())
    return eventos


class TestEventosDeProgresso:
    def test_emitir_cada_etapa_comeca_pendente(self):
        fila: queue.Queue[EventoProgresso] = queue.Queue()
        pipeline = _pipeline(fila=fila)
        pipeline.executar(_comando())
        pendentes = [e for e in _eventos(fila) if e.status == STATUS_PENDENTE]
        assert {e.etapa for e in pendentes} >= {ETAPA_COLETOR, ETAPA_ESTIMADOR, ETAPA_VEREDITO}

    def test_cada_etapa_passa_por_rodando_e_ok(self):
        fila: queue.Queue[EventoProgresso] = queue.Queue()
        pipeline = _pipeline(fila=fila)
        pipeline.executar(_comando())
        eventos = _eventos(fila)

        for etapa in (ETAPA_COLETOR, ETAPA_ESTIMADOR, ETAPA_ORCAMENTO, ETAPA_VEREDITO):
            da_etapa = [e for e in eventos if e.etapa == etapa]
            status = [e.status for e in da_etapa]
            assert STATUS_PENDENTE in status
            assert STATUS_RODANDO in status
            assert STATUS_OK in status
            # A ordem é sempre pendente -> rodando -> ok.
            assert status.index(STATUS_PENDENTE) < status.index(STATUS_RODANDO)
            assert status.index(STATUS_RODANDO) < status.index(STATUS_OK)

    def test_evento_tem_etapa_status_mensagem_e_resultado(self):
        fila: queue.Queue[EventoProgresso] = queue.Queue()
        pipeline = _pipeline(fila=fila)
        pipeline.executar(_comando())
        evento = next(e for e in _eventos(fila) if e.etapa == ETAPA_COLETOR and e.status == STATUS_OK)
        assert evento.etapa == ETAPA_COLETOR
        assert evento.status == STATUS_OK
        assert evento.mensagem
        assert isinstance(evento.resultado, dict)
        assert evento.resultado  # resultado parcial não vem vazio

    def test_evento_tem_serializacao(self):
        evento = EventoProgresso(etapa="X", status=STATUS_OK, mensagem="oi", resultado={"a": 1})
        dados = evento.to_dict()
        assert dados["etapa"] == "X"
        assert dados["status"] == STATUS_OK
        assert dados["resultado"] == {"a": 1}
        assert dados["timestamp"]

    def test_nivel_1_roda_so_o_coletor(self):
        fila: queue.Queue[EventoProgresso] = queue.Queue()
        pipeline = _pipeline(fila=fila)
        resultado = pipeline.executar(_comando(nivel=1))
        etapas = {e.etapa for e in resultado.etapas}
        assert etapas == {ETAPA_COLETOR}
        assert resultado.veredito is None
        assert resultado.estimativa is None

    def test_nivel_2_roda_estimativas_e_orcamento_sem_veredito(self):
        fila: queue.Queue[EventoProgresso] = queue.Queue()
        pipeline = _pipeline(fila=fila)
        resultado = pipeline.executar(_comando(nivel=2))
        etapas = {e.etapa for e in resultado.etapas}
        assert ETAPA_ESTIMADOR in etapas
        assert ETAPA_ORCAMENTO in etapas
        assert ETAPA_VEREDITO not in etapas
        assert ETAPA_RISCO not in etapas
        assert resultado.veredito is None

    def test_nivel_3_roda_tudo(self):
        pipeline = _pipeline()
        resultado = pipeline.executar(_comando(nivel=3))
        etapas = {e.etapa for e in resultado.etapas}
        assert {ETAPA_COLETOR, ETAPA_TRAFEGO, ETAPA_ESTIMADOR, ETAPA_RISCO, ETAPA_ORCAMENTO, ETAPA_VEREDITO} <= etapas
        assert resultado.veredito is not None


class TestErroComoDado:
    def test_http_erro_vira_evento_erro(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500, text="erro interno")

        fila: queue.Queue[EventoProgresso] = queue.Queue()
        pipeline = PipelineNSI(
            fetcher=FetcherSeguro(
                transporte=httpx.MockTransport(handler),
                resolver=lambda host: ["93.184.216.34"],
            ),
            fila=fila,
        )
        resultado = pipeline.executar(_comando())

        assert resultado.erros
        assert not resultado.ok
        assert any(e.status == STATUS_ERRO for e in _eventos(fila))

    def test_url_bloqueada_vira_erro_sem_excecao(self):
        fila: queue.Queue[EventoProgresso] = queue.Queue()
        pipeline = _pipeline(fila=fila)
        resultado = pipeline.executar(_comando(url="http://127.0.0.1:8080/"))
        assert resultado.erros
        assert not resultado.ok
        assert any(e.status == STATUS_ERRO for e in _eventos(fila))

    def test_falha_de_rede_vira_erro_sem_excecao(self):
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("sem rota", request=request)

        fila: queue.Queue[EventoProgresso] = queue.Queue()
        pipeline = PipelineNSI(
            fetcher=FetcherSeguro(
                transporte=httpx.MockTransport(handler),
                resolver=lambda host: ["93.184.216.34"],
            ),
            fila=fila,
        )
        resultado = pipeline.executar(_comando())
        assert resultado.erros
        assert any(e.status == STATUS_ERRO for e in _eventos(fila))


class TestCancelamento:
    def test_cancelar_antes_de_rodar_marca_cancelado(self):
        pipeline = _pipeline()
        pipeline.cancelar()
        assert pipeline.cancelado
        resultado = pipeline.executar(_comando())
        assert resultado.cancelado
        assert not resultado.ok

    def test_cancelamento_para_as_etapas_restantes(self):
        fila: queue.Queue[EventoProgresso] = queue.Queue()
        pipeline = _pipeline(fila=fila)
        pipeline.cancelar()
        pipeline.executar(_comando())
        eventos = _eventos(fila)
        assert any(e.status == "cancelado" for e in eventos)

    def test_cancelamento_durante_a_execucao(self):
        """Cancela durante a coleta: a thread para e o resultado sai cancelado."""
        fila: queue.Queue[EventoProgresso] = queue.Queue()
        liberador = threading.Event()

        def handler(request: httpx.Request) -> httpx.Response:
            # A resposta só chega depois que o cancelamento foi pedido.
            liberador.wait(timeout=5)
            return httpx.Response(200, text=HTML_OFERTA)

        pipeline = PipelineNSI(
            fetcher=FetcherSeguro(
                transporte=httpx.MockTransport(handler),
                resolver=lambda host: ["93.184.216.34"],
            ),
            fila=fila,
        )

        resultado_caixa: list = []

        def alvo():
            resultado_caixa.append(pipeline.executar(_comando()))

        thread = threading.Thread(target=alvo, daemon=True)
        thread.start()

        # Espera o coletor começar e cancela; depois libera a resposta.
        for _ in range(200):
            if any(e.etapa == ETAPA_COLETOR and e.status == STATUS_RODANDO for e in _eventos(fila)):
                break
            threading.Event().wait(0.01)
        pipeline.cancelar()
        liberador.set()
        thread.join(timeout=10)

        assert not thread.is_alive()
        assert resultado_caixa
        assert resultado_caixa[0].cancelado
        # As etapas que não chegaram a rodar saem como cancelado.
        assert any(e.status == "cancelado" for e in _eventos(fila))

    def test_evento_e_threading_event_sao_o_mesmo_mecanismo(self):
        pipeline = _pipeline()
        assert isinstance(pipeline.cancelamento, threading.Event)


class TestRunner:
    def test_roda_em_thread_e_devolve_eventos(self):
        fila: queue.Queue[EventoProgresso] = queue.Queue()
        pipeline = _pipeline(fila=fila)
        runner = RunnerPipelineNSI(pipeline)

        thread = runner.iniciar(_comando())
        assert thread is not threading.current_thread()
        thread.join(timeout=15)
        assert not thread.is_alive()

        assert runner.resultado is not None
        assert runner.resultado.ok
        eventos = _eventos(fila)
        assert any(e.etapa == ETAPA_VEREDITO and e.status == STATUS_OK for e in eventos)

    def test_aguardar_devolve_true_quando_terminou(self):
        runner = RunnerPipelineNSI(_pipeline())
        runner.iniciar(_comando())
        assert runner.aguardar(timeout=15) is True
        assert runner.resultado is not None

    def test_cancelar_pelo_runner(self):
        liberador = threading.Event()

        def handler(request: httpx.Request) -> httpx.Response:
            liberador.wait(timeout=5)
            return httpx.Response(200, text=HTML_OFERTA)

        fila: queue.Queue[EventoProgresso] = queue.Queue()
        pipeline = PipelineNSI(
            fetcher=FetcherSeguro(
                transporte=httpx.MockTransport(handler),
                resolver=lambda host: ["93.184.216.34"],
            ),
            fila=fila,
        )
        runner = RunnerPipelineNSI(pipeline)
        runner.iniciar(_comando())

        for _ in range(200):
            if any(e.etapa == ETAPA_COLETOR and e.status == STATUS_RODANDO for e in _eventos(fila)):
                break
            threading.Event().wait(0.01)
        runner.cancelar()
        liberador.set()
        runner.aguardar(timeout=10)

        assert runner.resultado is not None
        assert runner.resultado.cancelado

    def test_nao_roda_duas_vezes_em_simultaneo(self):
        liberador = threading.Event()

        def handler(request: httpx.Request) -> httpx.Response:
            liberador.wait(timeout=5)
            return httpx.Response(200, text=HTML_OFERTA)

        pipeline = PipelineNSI(
            fetcher=FetcherSeguro(
                transporte=httpx.MockTransport(handler),
                resolver=lambda host: ["93.184.216.34"],
            )
        )
        runner = RunnerPipelineNSI(pipeline)
        runner.iniciar(_comando())
        with pytest.raises(RuntimeError, match="já está rodando"):
            runner.iniciar(_comando())
        liberador.set()
        runner.aguardar(timeout=10)


class TestResultado:
    def test_to_dict_serializa_tudo(self):
        resultado = _pipeline().executar(_comando())
        dados = resultado.to_dict()
        assert "comando" in dados
        assert "etapas" in dados
        assert "ficha" in dados
        assert "erros" in dados
        assert dados["cancelado"] is False

    def test_veredito_tem_classe_e_justificativa_curta(self):
        resultado = _pipeline().executar(_comando())
        assert resultado.veredito is not None
        assert resultado.veredito.classe in (
            "VALE TESTAR",
            "TESTAR COM CAUTELA",
            "NÃO VALE",
            "DADOS INSUFICIENTES",
        )
        assert len(resultado.veredito.justificativa) <= 5
        assert 0 <= resultado.veredito.nota <= 100

    def test_ficha_coletada_tem_preco_medido(self):
        resultado = _pipeline().executar(_comando())
        ficha = resultado.ficha
        assert isinstance(ficha, FichaOferta)
        assert ficha.preco.disponivel
        assert ficha.preco.origem == "medido"
        assert ficha.preco.numero == pytest.approx(197.0)
