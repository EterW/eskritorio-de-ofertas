"""Testes das etapas novas do pipeline NSI no nível 3.

Cobre o que os blocos novos precisam garantir dentro do pipeline:

* RED TEAM e ESTRATEGISTA entram como etapas de verdade e passam por
  pendente → rodando → ok;
* o MATERIAL ORIGINAL só é gerado com o botão confirmado, e respeita
  ``perguntar_antes_de_gerar``;
* a ENTRADA DE OFERTAS aparece no resultado e no relatório;
* erro do LLM local não derruba o pipeline.
"""

from __future__ import annotations

import queue
from pathlib import Path
from typing import Any

import httpx

from escritorio.ia.nsi_comando import ComandoNSI
from escritorio.ia.nsi_fetcher import FetcherSeguro
from escritorio.orquestrador.nsi_pipeline import (
    ETAPA_ESTRATEGA,
    ETAPA_MATERIAL,
    ETAPA_RED_TEAM,
    STATUS_OK,
    STATUS_PENDENTE,
    STATUS_RODANDO,
    EventoProgresso,
    PipelineNSI,
)
from escritorio.orquestrador.nsi_relatorio import GeradorRelatorioNSI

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
  <a href="/checkout">Finalizar compra</a>
  <script src="https://www.googletagmanager.com/gtag/js?id=GTM-123"></script>
  <script src="https://connect.facebook.net/en_US/fbevents.js"></script>
</body>
</html>
"""


def _comando(nivel: int = 3, **kwargs: Any) -> ComandoNSI:
    return ComandoNSI(
        url=kwargs.pop("url", "https://oferta-fake.test/curso"),
        nivel=nivel,
        observacoes=kwargs.pop("observacoes", ""),
        parametros=kwargs.pop("parametros", {}),
        **kwargs,
    )


def _fetcher(html: str = HTML_OFERTA) -> FetcherSeguro:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=html)

    return FetcherSeguro(
        transporte=httpx.MockTransport(handler),
        resolver=lambda host: ["93.184.216.34"],
    )


def _pipeline(**kwargs: Any) -> PipelineNSI:
    return PipelineNSI(fetcher=_fetcher(), **kwargs)


def _eventos(fila: queue.Queue[EventoProgresso]) -> list[EventoProgresso]:
    eventos: list[EventoProgresso] = []
    while not fila.empty():
        eventos.append(fila.get_nowait())
    return eventos


class ClienteFalso:
    """Ollama falso que devolve payloads por bloco."""

    def __init__(self, *, erro: Exception | None = None) -> None:
        self.erro = erro
        self.chamadas = 0

    async def chat_json_livre(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        json_schema: dict[str, Any],
        max_attempts: int = 2,
    ) -> dict[str, Any]:
        self.chamadas += 1
        if self.erro is not None:
            raise self.erro
        if "riscos" in json_schema.get("properties", {}):
            return {
                "riscos": [],
                "fragilidades": ["fragilidade de teste"],
                "invalidadores": ["invalidador de teste"],
                "avisos_legais": [],
                "conclusao": "conclusão de teste",
            }
        if "angulo" in json_schema.get("properties", {}):
            return {
                "angulo": "ângulo de teste",
                "promessa": "promessa de teste",
                "estrutura_oferta": ["dor", "promessa"],
                "funil": ["tráfego", "checkout"],
                "stack_sugerida": ["Meta Ads"],
                "plano_7_dias": ["dia 1 de teste"],
                "metricas_decisao": ["CPA real"],
                "criterio_parada": ["cota do bolso"],
                "hipoteses": ["tática de teste"],
            }
        if "gancho" in json_schema.get("properties", {}):
            return {
                "gancho": "Gancho original de teste",
                "roteiro": ["Bloco 1 de teste"],
                "cta": "Comenta EU QUERO",
                "legenda": "Legenda de teste",
                "hashtags": ["#teste"],
            }
        return {
            "origens": [],
            "sinais": [],
            "utms": [],
            "lacunas": [],
        }


class TestEtapasNovas:
    def test_red_team_e_estrategista_passam_pelo_ciclo_de_eventos(self) -> None:
        fila: queue.Queue[EventoProgresso] = queue.Queue()
        pipeline = _pipeline(fila=fila)
        pipeline.executar(_comando(nivel=3))
        eventos = _eventos(fila)

        for etapa in (ETAPA_RED_TEAM, ETAPA_ESTRATEGA, ETAPA_MATERIAL):
            status = [e.status for e in eventos if e.etapa == etapa]
            assert STATUS_PENDENTE in status
            assert STATUS_RODANDO in status
            assert STATUS_OK in status
            assert status.index(STATUS_PENDENTE) < status.index(STATUS_RODANDO)
            assert status.index(STATUS_RODANDO) < status.index(STATUS_OK)

    def test_resultado_carrega_os_blocos_novos(self) -> None:
        resultado = _pipeline().executar(_comando(nivel=3))
        assert resultado.trafego is not None
        assert resultado.trafego.origens
        assert resultado.risco is not None
        assert resultado.risco.riscos
        assert resultado.estrategia is not None
        assert resultado.estrategia.plano_7_dias
        assert resultado.plano_replicacao

    def test_red_team_nao_altera_o_veredito(self) -> None:
        pipeline = _pipeline()
        resultado = pipeline.executar(_comando(nivel=3))
        assert resultado.veredito is not None
        # O veredito continua vindo do RevisorRisco (etapa REVISOR DE RISCO),
        # e o RED TEAM é só aviso.
        assert resultado.veredito.revisao_risco is not None

    def test_material_so_gera_com_botao_confirmado(self) -> None:
        resultado = _pipeline().executar(_comando(nivel=3))
        assert resultado.material is None
        assert resultado.material_decisao is not None
        assert resultado.material_decisao["gerar"] is False
        assert resultado.material_decisao["perguntou"] is True

    def test_material_gera_com_botao_confirmado(self) -> None:
        cliente = ClienteFalso()
        resultado = _pipeline(cliente_llm=cliente).executar(
            _comando(nivel=3, parametros={"gerar_material": "sim"})
        )
        assert resultado.material is not None
        assert resultado.material.ok
        assert resultado.material.gancho == "Gancho original de teste"

    def test_llm_quebrado_nao_derruba_o_pipeline(self) -> None:
        cliente = ClienteFalso(erro=RuntimeError("ollama fora"))
        resultado = _pipeline(cliente_llm=cliente).executar(_comando(nivel=3))
        assert resultado.ficha is not None
        assert resultado.veredito is not None
        assert resultado.risco is not None
        assert resultado.estrategia is not None

    def test_estrategista_usa_o_pocket_cap(self) -> None:
        resultado = _pipeline(pocket_cap=140.0).executar(_comando(nivel=3))
        assert resultado.estrategia is not None
        texto = " ".join(resultado.estrategia.plano_7_dias)
        assert "20.00" in texto

    def test_entrada_de_ofertas_entra_no_resultado(self) -> None:
        resultado = _pipeline().executar(_comando(nivel=3))
        assert resultado.entrada is not None
        assert resultado.entrada.fontes.fontes
        assert resultado.entrada.carregado is True

    def test_to_dict_serializa_os_blocos_novos(self) -> None:
        dados = _pipeline().executar(_comando(nivel=3)).to_dict()
        for chave in ("trafego", "risco", "estrategia", "material_decisao", "entrada"):
            assert chave in dados


class TestRelatorioComBlocosNovos:
    def test_relatorio_tem_red_team_e_estrategista(self, tmp_path: Path) -> None:
        resultado = _pipeline().executar(_comando(nivel=3))
        relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
        markdown = relatorio.markdown
        assert "RED TEAM" in markdown
        assert "Plano de 7 dias" in markdown
        assert "O que invalidaria o veredito" in markdown

    def test_relatorio_documenta_como_cada_fonte_foi_acessada(self, tmp_path: Path) -> None:
        resultado = _pipeline().executar(_comando(nivel=3))
        relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
        markdown = relatorio.markdown
        assert "Como cada fonte foi acessada" in markdown
        assert "Biblioteca de Anúncios da Meta" in markdown
        assert "Google Ads Transparency Center" in markdown
        assert "TikTok Creative Center" in markdown
        assert "colagem manual de URL pelo dono" in markdown

    def test_relatorio_registra_que_o_material_aguarda_confirmacao(self, tmp_path: Path) -> None:
        resultado = _pipeline().executar(_comando(nivel=3))
        relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
        assert "confirmar o botão de gerar" in relatorio.markdown

    def test_relatorio_com_material_gerado(self, tmp_path: Path) -> None:
        resultado = _pipeline(cliente_llm=ClienteFalso()).executar(
            _comando(nivel=3, parametros={"gerar_material": "sim"})
        )
        relatorio = GeradorRelatorioNSI(tmp_path).gerar(resultado)
        assert "Gancho original de teste" in relatorio.markdown
