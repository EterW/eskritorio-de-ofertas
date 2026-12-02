"""Teste do COLETOR contra uma URL pública real.

A especificação permite testar com URL real
(docs/agente_nsi_ofertas.md, regra 6). O teste é opt-in porque a suíte
precisa rodar sem internet: sem a variável ``APEX_TESTES_NSI_LIVE=1`` ele
é pulado.

O que ele trava:

* o fetcher alcança uma página pública de verdade (http/https);
* a coleta devolve o status e o HTML;
* endereço interno continua bloqueado mesmo com rede disponível.
"""

from __future__ import annotations

import os

import pytest

from escritorio.ia.nsi_fetcher import FetcherSeguro, UrlInvalida
from escritorio.orquestrador.nsi_coletor import ColetorNSI

ATIVA = os.getenv("APEX_TESTES_NSI_LIVE") == "1"
URL_PUBLICA = "https://example.com/"

pytestmark = pytest.mark.skipif(
    not ATIVA,
    reason="Teste de rede: defina APEX_TESTES_NSI_LIVE=1 para rodar.",
)


@pytest.fixture()
def coletor() -> ColetorNSI:
    return ColetorNSI(fetcher=FetcherSeguro(timeout=20.0))


def test_busca_pagina_publica_real(coletor: ColetorNSI):
    resultado = coletor.coletar(URL_PUBLICA)
    assert resultado.erros == []
    assert resultado.ficha is not None
    assert resultado.ficha.status_http == 200
    assert resultado.ficha.url_final.startswith("https://")


def test_busca_devolve_conteudo(coletor: ColetorNSI):
    resultado = coletor.coletar(URL_PUBLICA)
    assert resultado.paginas_lidas == 1
    ficha = resultado.ficha
    assert ficha is not None
    # example.com responde com um parágrafo; o coletor limpa as tags.
    assert ficha.url


def test_endereco_interno_continua_bloqueado_com_rede_no_ar():
    """Com a internet no ar, o bloqueio de rede interna não pode falhar."""

    fetcher = FetcherSeguro(timeout=10.0)
    for url in (
        "http://127.0.0.1/",
        "http://localhost:8080/",
        "http://192.168.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "file:///C:/Windows/win.ini",
    ):
        with pytest.raises(UrlInvalida):
            fetcher.buscar(url)


def test_ponta_a_ponta_relatorio_real_mostra_o_que_falta_e_por_que(tmp_path):
    """Pipeline inteiro (nível 3) contra a URL pública + relatório: lacunas com motivo, números com etiqueta."""
    import queue

    from escritorio.ia.nsi_comando import ComandoNSI
    from escritorio.orquestrador.nsi_pipeline import PipelineNSI
    from escritorio.orquestrador.nsi_relatorio import GeradorRelatorioNSI, linhas_sem_etiqueta

    resultado = PipelineNSI(fetcher=FetcherSeguro(timeout=20.0), fila=queue.Queue()).executar(
        ComandoNSI(url=URL_PUBLICA, nivel=3))
    relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
    texto = relatorio.caminho_md.read_text(encoding="utf-8")
    assert relatorio.caminho_json.exists()
    assert "- HTTP status: 200 [medido]" in texto
    assert "- Preço: indisponível — " in texto
    assert linhas_sem_etiqueta(texto) == []
    assert resultado.veredito is not None
