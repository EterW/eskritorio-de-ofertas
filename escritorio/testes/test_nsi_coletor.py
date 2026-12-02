"""Testes do COLETOR do agente NSI.

O coletor é determinístico sobre o HTML: sem IA, sem invenção. Cada número
sai com a etiqueta de origem correta.
"""

from __future__ import annotations

import httpx
import pytest

from escritorio.ia.nsi_fetcher import FetcherSeguro
from escritorio.orquestrador.nsi_coletor import ColetorNSI

# Resolver de teste: o host falso resolve para um IP público.
RESOLVER_FALSO = lambda host: ["93.184.216.34"]  # noqa: E731

HTML_COMPLETO = """
<!doctype html>
<html>
<head>
  <title>Curso de Tráfego Pago</title>
  <meta property="og:title" content="Curso de Tráfego Pago">
  <meta name="generator" content="Kiwify">
  <meta property="product:price:amount" content="197">
  <meta property="og:description" content="Aprenda a rodar campanhas">
</head>
<body>
  <p>de R$ 297 por R$ 197</p>
  <p>Garantia de 7 dias incondicional.</p>
  <p>Ultimas 10 vagas.</p>
  <p>Mais de 5.000 alunos já compraram.</p>
  <p>CNPJ 12.345.678/0001-90</p>
  <p>Fale conosco: ofertas@exemplo-fake.test</p>
  <a href="/checkout">Finalizar compra</a>
  <a href="/carrinho">Ir para o carrinho</a>
  <a href="/obrigado">Obrigado!</a>
  <a href="/privacidade">Política de privacidade</a>
  <a href="/termos">Termos e condições</a>
  <script src="https://www.googletagmanager.com/gtag/js?id=GTM-123"></script>
  <script src="https://connect.facebook.net/en_US/fbevents.js"></script>
  <p>Resultados não são garantidos. Consulte um médico.</p>
</body>
</html>
"""


def _coletor(html: str = HTML_COMPLETO, status: int = 200) -> ColetorNSI:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, text=html)

    return ColetorNSI(
        fetcher=FetcherSeguro(transporte=httpx.MockTransport(handler), resolver=RESOLVER_FALSO)
    )


class TestExtracao:
    def test_nome_e_preco(self):
        resultado = _coletor().coletar("https://oferta-fake.test/curso")
        ficha = resultado.ficha
        assert ficha is not None
        assert ficha.nome.valor == "Curso de Tráfego Pago"
        assert ficha.nome.origem == "medido"
        # Menor preço achado = preço atual; maior = preço original.
        assert ficha.preco.numero == pytest.approx(197.0)
        assert ficha.preco_original.numero == pytest.approx(297.0)
    def test_stack_e_pixels(self):
        ficha = _coletor().coletar("https://oferta-fake.test/curso").ficha
        assert ficha is not None
        assert "Kiwify" in ficha.stack
        # Sem duplicata por variação de caixa ("Kiwify" e "kiwify").
        assert len(ficha.stack) == len({item.lower() for item in ficha.stack})
        assert "Google Tag Manager (gtag)" in ficha.pixels
        assert "Meta Pixel" in ficha.pixels

    def test_garantia_urgencia_e_prova_social(self):
        ficha = _coletor().coletar("https://oferta-fake.test/curso").ficha
        assert ficha is not None
        # A garantia para no fim da frase: não vira "garantia + urgência + prova".
        assert "garantia" in ficha.garantia.valor.lower()
        assert "vagas" not in ficha.garantia.valor.lower()
        assert "vagas" in ficha.urgencia.valor.lower()
        assert "5.000" in ficha.prova_social.valor
        # Texto também carrega a etiqueta de origem.
        assert ficha.garantia.origem == "medido"

    def test_cnpj_e_contatos(self):
        ficha = _coletor().coletar("https://oferta-fake.test/curso").ficha
        assert ficha is not None
        assert "12.345.678/0001-90" in ficha.cnpj
        assert "ofertas@exemplo-fake.test" in ficha.contatos

    def test_links_de_funil(self):
        ficha = _coletor().coletar("https://oferta-fake.test/curso").ficha
        assert ficha is not None
        tipos = {link["tipo"] for link in ficha.links_funil}
        assert {"checkout", "carrinho", "obrigado"} <= tipos

    def test_politicas_e_avisos_legais(self):
        ficha = _coletor().coletar("https://oferta-fake.test/curso").ficha
        assert ficha is not None
        assert "privacidade" in ficha.politicas
        assert any("garantid" in aviso.lower() for aviso in ficha.avisos_legais)

    def test_utms_e_origem_de_trafego(self):
        ficha = _coletor().coletar(
            "https://oferta-fake.test/curso?utm_source=facebook&utm_campaign=vendas"
        ).ficha
        assert ficha is not None
        assert "utm_source=facebook" in ficha.utms
        assert any(item["origem"] == "social" for item in ficha.origem_trafego)

    def test_sinais_de_escala(self):
        ficha = _coletor().coletar("https://oferta-fake.test/curso").ficha
        assert ficha is not None
        assert ficha.sinais_escala
        assert all("sinal" in sinal and "indica" in sinal for sinal in ficha.sinais_escala)


class TestLimitacoes:
    def test_registra_a_limitacao_de_pixel_de_gtm(self):
        ficha = _coletor().coletar("https://oferta-fake.test/curso").ficha
        assert ficha is not None
        assert any("GTM" in limite for limite in ficha.limitacoes)

    def test_registra_ausencia_de_link_de_funil(self):
        ficha = _coletor("<html><body><p>so texto</p></body></html>").coletar(
            "https://oferta-fake.test/curso"
        ).ficha
        assert ficha is not None
        assert any("carrinho" in limite.lower() for limite in ficha.limitacoes)


class TestAusenciaDeDados:
    def test_pagina_sem_preco_deixa_indisponivel(self):
        html = "<html><head><title>Sem preço</title></head><body><p>ola</p></body></html>"
        ficha = _coletor(html).coletar("https://oferta-fake.test/x").ficha
        assert ficha is not None
        assert not ficha.preco.disponivel
        assert ficha.preco.origem == "indisponivel"
        assert ficha.preco.valor is None

    def test_comissao_ausente_e_indisponivel(self):
        ficha = _coletor().coletar("https://oferta-fake.test/curso").ficha
        assert ficha is not None
        assert not ficha.comissao.disponivel
        assert ficha.comissao.origem == "indisponivel"


class TestParametrosDoDono:
    def test_preco_informado_tem_a_origem_certa(self):
        resultado = _coletor().coletar(
            "https://oferta-fake.test/curso",
            parametros={"preco": 99.0},
        )
        ficha = resultado.ficha
        assert ficha is not None
        assert ficha.preco.origem == "informado_pelo_dono"
        assert ficha.preco.numero == pytest.approx(99.0)

    def test_comissao_informada(self):
        resultado = _coletor().coletar(
            "https://oferta-fake.test/curso",
            parametros={"comissao": 40.0},
        )
        ficha = resultado.ficha
        assert ficha is not None
        assert ficha.comissao.origem == "informado_pelo_dono"
        assert ficha.comissao.numero == pytest.approx(40.0)


class TestErrosComoDado:
    def test_http_500_vira_erro(self):
        resultado = _coletor(status=500).coletar("https://oferta-fake.test/curso")
        assert resultado.ficha is None
        assert resultado.erros
        assert "500" in resultado.erros[0]

    def test_url_bloqueada_vira_erro(self):
        resultado = _coletor().coletar("http://127.0.0.1:8080/")
        assert resultado.ficha is None
        assert resultado.erros
