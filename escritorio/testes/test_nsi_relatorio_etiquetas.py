"""Relatório NSI: todo número com etiqueta e todo "indisponível" com o motivo."""

from __future__ import annotations

import queue
import re
from pathlib import Path

import httpx
import pytest

from escritorio.ia.nsi_comando import ComandoNSI, parametros_das_observacoes
from escritorio.ia.nsi_fetcher import FetcherSeguro
from escritorio.orquestrador.nsi_pipeline import PipelineNSI
from escritorio.orquestrador.nsi_relatorio import GeradorRelatorioNSI, linhas_sem_etiqueta
from escritorio.testes.test_nsi_pipeline import HTML_OFERTA

HTML_SEM_PRECO = "<html><head><title>Mentoria</title></head><body><p>Lista de espera</p></body></html>"


def _relatorio(tmp_path: Path, html: str, observacoes: str = "") -> str:
    fetcher = FetcherSeguro(transporte=httpx.MockTransport(lambda r: httpx.Response(200, text=html)),
                            resolver=lambda host: ["93.184.216.34"])
    comando = ComandoNSI(url="https://oferta.test/curso", nivel=3, observacoes=observacoes,
                         parametros=parametros_das_observacoes(observacoes))
    resultado = PipelineNSI(fetcher=fetcher, fila=queue.Queue()).executar(comando)
    return GeradorRelatorioNSI(tmp_path).gerar(resultado).markdown


@pytest.mark.parametrize("html", [HTML_OFERTA, HTML_SEM_PRECO])
def test_nenhum_numero_sem_etiqueta(tmp_path: Path, html: str) -> None:
    markdown = _relatorio(tmp_path, html)
    assert linhas_sem_etiqueta(markdown) == []


def test_indisponivel_diz_o_motivo(tmp_path: Path) -> None:
    markdown = _relatorio(tmp_path, HTML_SEM_PRECO)
    preco = next(linha for linha in markdown.splitlines() if linha.startswith("- Preço:"))
    assert "indisponível — " in preco and "preço" in preco.split("—", 1)[1]
    sem_motivo = [linha for linha in markdown.splitlines()
                  if re.fullmatch(r"- [^:]+: indisponível", linha.strip())]
    assert sem_motivo == []


def test_numeros_do_dono_aparecem_como_informados(tmp_path: Path) -> None:
    markdown = _relatorio(tmp_path, HTML_OFERTA, "vi 40 anúncios ativos, no ar há 12 dias")
    campanha = next(linha for linha in markdown.splitlines() if linha.startswith("Números de campanha"))
    assert "40" in campanha and "[informado_pelo_dono]" in campanha


def test_detector_acha_numero_solto() -> None:
    texto = "## 1. Resumo e veredito\n\n- Nota: 63\n- Preço: R$ 10,00 [medido]\n"
    assert linhas_sem_etiqueta(texto) == ["- Nota: 63"]
