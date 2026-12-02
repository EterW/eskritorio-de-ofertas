"""Testes do RELATÓRIO do agente NSI.

O relatório vai para ``settings.reports_dir / "ofertas"`` com o nome
``<dominio>_<data>.md`` e ``<dominio>_<data>.json``, e tem as 10 seções da
especificação.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from escritorio.ia.nsi_comando import ComandoNSI
from escritorio.ia.nsi_fetcher import FetcherSeguro
from escritorio.orquestrador.nsi_pipeline import PipelineNSI
from escritorio.orquestrador.nsi_relatorio import TITULOS, GeradorRelatorioNSI

HTML = """
<html>
<head><title>Oferta de Teste</title><meta property="product:price:amount" content="197"></head>
<body>
  <p>R$ 197</p>
  <p>Garantia de 7 dias</p>
  <p>Mais de 1.000 alunos compraram</p>
  <a href="/checkout">Finalizar compra</a>
  <script src="https://www.googletagmanager.com/gtag/js?id=GTM-1"></script>
</body>
</html>
"""


@pytest.fixture()
def resultado():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=HTML)

    pipeline = PipelineNSI(
        fetcher=FetcherSeguro(
            transporte=httpx.MockTransport(handler),
            resolver=lambda host: ["93.184.216.34"],
        )
    )
    comando = ComandoNSI(
        url="https://Oferta-Fake.test/curso",
        nivel=3,
        observacoes="minha comissão é 40",
        parametros={"comissao": 40.0},
    )
    return pipeline.executar(comando)


class TestGeracao:
    def test_grava_md_e_json_na_pasta_ofertas(self, resultado, tmp_path: Path):
        gerador = GeradorRelatorioNSI(tmp_path)
        relatorio = gerador.gerar(resultado)

        assert relatorio.caminho_md.parent == tmp_path / "ofertas"
        assert relatorio.caminho_md.exists()
        assert relatorio.caminho_json.exists()
        assert relatorio.caminho_md.suffix == ".md"
        assert relatorio.caminho_json.suffix == ".json"

    def test_nome_do_arquivo_tem_dominio_e_data(self, resultado, tmp_path: Path):
        relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
        nome = relatorio.caminho_md.name
        assert nome.startswith("oferta-fake.test_")
        assert nome.endswith(".md")
        # A data no nome: AAAA-MM-DD
        data = nome[len("oferta-fake.test_"):-3]
        assert len(data) == 10 and data[4] == "-" and data[7] == "-"

    def test_json_e_valido_e_tem_o_resultado(self, resultado, tmp_path: Path):
        relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
        dados = json.loads(relatorio.caminho_json.read_text(encoding="utf-8"))
        assert dados["agente"] == "NSI"
        assert dados["secoes"] == list(TITULOS)
        assert dados["resultado"]["ficha"]["url"]
        assert dados["comando"]["nivel"] == 3


class TestSecoes:
    def test_markdown_tem_as_dez_secoes(self, resultado, tmp_path: Path):
        relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
        markdown = relatorio.caminho_md.read_text(encoding="utf-8")
        for titulo in TITULOS:
            assert f"## {titulo}" in markdown

    def test_ordem_das_secoes(self, resultado, tmp_path: Path):
        relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
        markdown = relatorio.caminho_md.read_text(encoding="utf-8")
        posicoes = [markdown.index(f"## {titulo}") for titulo in TITULOS]
        assert posicoes == sorted(posicoes)

    def test_relatorio_tem_10_titulos(self):
        assert len(TITULOS) == 10
        assert TITULOS[0].startswith("1.")
        assert TITULOS[-1].startswith("10.")


class TestRegrasDeNumero:
    def test_todo_numero_tem_etiqueta_de_origem(self, resultado, tmp_path: Path):
        relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
        markdown = relatorio.caminho_md.read_text(encoding="utf-8")
        # As etiquetas oficiais aparecem no relatório.
        assert "[medido]" in markdown
        assert "[estimado]" in markdown
        assert "[informado_pelo_dono]" in markdown

    def test_dado_ausente_vira_indisponivel(self, resultado, tmp_path: Path):
        relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
        markdown = relatorio.caminho_md.read_text(encoding="utf-8")
        assert "indisponível" in markdown

    def test_sem_segredo_no_arquivo(self, resultado, tmp_path: Path):
        relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
        markdown = relatorio.caminho_md.read_text(encoding="utf-8")
        for proibido in ("API_KEY", "TOKEN=", "SECRET=", "password", ".env"):
            assert proibido not in markdown


class TestFontes:
    def test_documenta_como_cada_fonte_foi_acessada(self, resultado, tmp_path: Path):
        relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
        markdown = relatorio.caminho_md.read_text(encoding="utf-8")
        assert "Como cada fonte foi acessada" in markdown
        assert "Biblioteca de Anúncios da Meta" in markdown
        assert "Google Ads Transparency Center" in markdown
        assert "TikTok Creative Center" in markdown
        assert "oferta-fake.test" in markdown

    def test_registra_a_limitacao_de_pixel(self, resultado, tmp_path: Path):
        relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
        markdown = relatorio.caminho_md.read_text(encoding="utf-8")
        assert "web pixel" in markdown
