"""Robustez da análise de ofertas: cada falha vira mensagem clara, nunca exceção solta.

Rede sempre simulada (httpx.MockTransport + resolver falso).
"""

from __future__ import annotations

import queue

import httpx
import pytest

from escritorio.ia import nsi_fetcher as f
from escritorio.ia.nsi_comando import ComandoNSI, parametros_das_observacoes
from escritorio.ia.nsi_fetcher import ErroFetcher, FetcherSeguro, HostNaoResolvido, UrlInvalida
from escritorio.orquestrador.nsi_coletor import ColetorNSI
from escritorio.orquestrador.nsi_pipeline import ETAPA_ESTIMADOR, PipelineNSI
from escritorio.testes.test_nsi_pipeline import HTML_OFERTA

IP_PUBLICO = "93.184.216.34"
HTML_CAPTCHA = "<html><head><title>Just a moment...</title></head><body>cf-challenge captcha</body></html>"
HTML_SEM_PRECO = "<html><head><title>Mentoria X</title></head><body><p>Entre na lista de espera.</p></body></html>"


def _fetcher(handler, resolver=lambda host: [IP_PUBLICO], timeout: float = 15.0) -> FetcherSeguro:
    return FetcherSeguro(transporte=httpx.MockTransport(handler), resolver=resolver, timeout=timeout)


def _resposta(status: int = 200, html: str = HTML_OFERTA, headers: dict[str, str] | None = None):
    return lambda request: httpx.Response(status, text=html, headers=headers or {})


# ------------------------------------------------------------------ fetcher

def test_dns_que_nao_resolve_vira_mensagem_clara() -> None:
    with pytest.raises(HostNaoResolvido) as exc:
        _fetcher(_resposta(), resolver=lambda host: []).buscar("https://nao-existe.test/x")
    assert "não resolve" in str(exc.value)


def test_sem_internet_vira_mensagem_clara() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("[Errno 11001] getaddrinfo failed", request=request)

    with pytest.raises(ErroFetcher) as exc:
        _fetcher(handler).buscar("https://oferta.test/")
    assert exc.value.motivo == f.MOTIVO_CONEXAO
    assert "internet" in str(exc.value)


def test_timeout_vira_mensagem_com_segundos() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("lento demais", request=request)

    with pytest.raises(ErroFetcher) as exc:
        _fetcher(handler, timeout=7).buscar("https://oferta.test/")
    assert exc.value.motivo == f.MOTIVO_TIMEOUT
    assert "7 s" in str(exc.value)


def test_redirecionamento_relativo_e_resolvido_e_checado() -> None:
    visitas: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        visitas.append(str(request.url))
        if request.url.path == "/":
            return httpx.Response(302, headers={"location": "/oferta?x=1"})
        return httpx.Response(200, text=HTML_OFERTA)

    resposta = _fetcher(handler).buscar("https://oferta.test/")
    assert resposta.url_final == "https://oferta.test/oferta?x=1"
    assert visitas == ["https://oferta.test/", "https://oferta.test/oferta?x=1"]


@pytest.mark.parametrize("destino", ["http://127.0.0.1/admin", "//10.0.0.5/x", "http://[::1]/", "http://localhost/"])
def test_redirecionamento_para_endereco_interno_e_recusado(destino: str) -> None:
    pedidos: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        pedidos.append(str(request.url))
        return httpx.Response(302, headers={"location": destino})

    with pytest.raises(UrlInvalida) as exc:
        _fetcher(handler).buscar("https://oferta.test/")
    assert "redirecionou" in str(exc.value)
    assert pedidos == ["https://oferta.test/"]  # o destino interno nunca é aberto


@pytest.mark.parametrize(("status", "html", "motivo"), [
    (403, "<html>forbidden</html>", f.MOTIVO_BLOQUEADO),
    (429, "<html>slow down</html>", f.MOTIVO_LIMITE),
    (200, HTML_CAPTCHA, f.MOTIVO_CAPTCHA),
    (403, HTML_CAPTCHA, f.MOTIVO_CAPTCHA),
    (404, "<html>nope</html>", f.MOTIVO_NAO_ENCONTRADO),
    (503, "<html>down</html>", f.MOTIVO_ERRO_SERVIDOR),
    (200, HTML_OFERTA, None),
])
def test_diagnosticar_resposta(status: int, html: str, motivo: str | None) -> None:
    assert f.diagnosticar_resposta(status, html) == motivo


# ------------------------------------------------------------------ coletor

@pytest.mark.parametrize(("status", "html", "trecho"), [
    (403, "<html>forbidden</html>", "recusou o acesso automático"),
    (429, "<html>x</html>", "muitas requisições"),
    (200, HTML_CAPTCHA, "verificação humana"),
    (503, "<html>x</html>", "erro no servidor"),
])
def test_coletor_bloqueio_vira_erro_legivel(status: int, html: str, trecho: str) -> None:
    resultado = ColetorNSI(_fetcher(_resposta(status, html))).coletar("https://oferta.test/")
    assert resultado.ficha is None
    assert any(trecho in erro for erro in resultado.erros), resultado.erros


def test_pagina_sem_preco_fica_indisponivel_com_motivo() -> None:
    resultado = ColetorNSI(_fetcher(_resposta(200, HTML_SEM_PRECO))).coletar("https://oferta.test/")
    assert resultado.ficha is not None
    assert not resultado.ficha.preco.disponivel
    assert resultado.ficha.preco.nota


# ------------------------------------------------------------------ pipeline

class _LLMDesligado:
    async def chat_json_livre(self, *args: object, **kwargs: object) -> object:
        raise httpx.ConnectError("Ollama desligado")


def _comando(**kwargs: object) -> ComandoNSI:
    return ComandoNSI(url="https://oferta.test/curso", nivel=3, **kwargs)  # type: ignore[arg-type]


def test_ollama_desligado_etapas_continuam_e_limitacao_registrada() -> None:
    pipeline = PipelineNSI(fetcher=_fetcher(_resposta()), cliente_llm=_LLMDesligado())
    resultado = pipeline.executar(_comando())
    assert resultado.veredito is not None and resultado.orcamento is not None
    assert not resultado.erros
    assert resultado.trafego is not None
    assert "LLM indisponível" in " ".join(resultado.trafego.lacunas + resultado.trafego.linhas)


def test_excecao_inesperada_numa_etapa_vira_dado_com_detalhe(monkeypatch: pytest.MonkeyPatch) -> None:
    fila: queue.Queue = queue.Queue()
    pipeline = PipelineNSI(fetcher=_fetcher(_resposta()), fila=fila)

    def quebra(*args: object, **kwargs: object) -> object:
        raise ZeroDivisionError("conta impossível")

    monkeypatch.setattr(pipeline.estimador, "estimar", quebra)
    resultado = pipeline.executar(_comando())
    assert resultado.ficha is not None
    assert any("conta impossível" in e for e in resultado.erros)
    assert "Traceback" in resultado.detalhe_erro
    assert resultado.etapa_com_erro == ETAPA_ESTIMADOR


# ------------------------------------------------------------------ dados informados pelo dono

def test_observacoes_em_linguagem_natural_viram_dado_informado() -> None:
    params = parametros_das_observacoes("vi 40 anúncios ativos, no ar há 12 dias, 5 versões")
    assert params["anuncios_ativos"] == 40
    assert params["dias_no_ar"] == 12
    assert params["versoes"] == 5


def test_sinal_informado_pelo_dono_entra_no_trafego() -> None:
    pipeline = PipelineNSI(fetcher=_fetcher(_resposta()))
    comando = _comando(observacoes="vi 40 anúncios ativos", parametros=parametros_das_observacoes("vi 40 anúncios ativos"))
    resultado = pipeline.executar(comando)
    assert resultado.trafego is not None
    informados = [s for s in resultado.trafego.sinais if s.get("fonte") == "informado pelo dono"]
    assert informados and "40" in informados[0]["sinal"]
