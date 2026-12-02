"""Fluxo ponta a ponta pela interface (SDL dummy), usado pelo teste e pelo script de capturas.

Radar importa a página salva → a OPORTUNIDADE entra na lista da Análise de Ofertas → o dono abre os anúncios,
escolhe a página e cola o link → análise até o veredito → relatório → "Gerar material original" confirmado.
Depois, o mesmo com um link colado à mão. Sem rede: fetcher falso (página fixa) e gerador de material falso.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from escritorio.ia.nsi_fetcher import FetcherSeguro
from escritorio.orquestrador.nsi_material import MaterialOriginal
from escritorio.orquestrador.nsi_pipeline import PipelineNSI
from escritorio.testes.apoio_ui import clicar, clicar_em, controle, digitar, esperar, frames
from escritorio.testes.test_nsi_pipeline import HTML_OFERTA
from escritorio.ui.aplicacao import Aplicacao

FIXTURES = Path(__file__).parent / "fixtures" / "radar"
PAGINA_SALVA = FIXTURES / "lista_kiwify_oportunidade.html"
PRODUTO = "Foco Total"
LINK_ESCOLHIDO = "https://foco-total.test/oferta"
LINK_MANUAL = "https://oferta-manual.test/curso"
HOJE = date(2026, 12, 2)
LIMITE_S = 20.0


class GeradorFalso:
    """Material original sem LLM (o teste só confere que a geração passou pela confirmação)."""

    chamadas: list[Any] = []

    async def gerar(self, ficha: Any, **kwargs: Any) -> MaterialOriginal:
        GeradorFalso.chamadas.append(ficha)
        return MaterialOriginal(formato="video", gancho="Gancho original", roteiro=["Cena 1", "Cena 2"],
                                cta="Saiba mais", legenda="Legenda original")


def _clicar_aba(app: Aplicacao, rotulo: str) -> None:
    if any(c.rotulo == rotulo for c in app.quadro.controles):
        clicar(app, rotulo)


def preparar(app: Aplicacao) -> list[str]:
    """Liga as peças falsas; devolve a lista onde os links abertos no navegador são anotados."""
    abertos: list[str] = []
    fetcher = FetcherSeguro(transporte=httpx.MockTransport(lambda r: httpx.Response(200, text=HTML_OFERTA)),
                            resolver=lambda host: ["93.184.216.34"])
    servicos = app.servicos
    servicos.nsi.fabrica_pipeline = lambda fila: PipelineNSI(fetcher=fetcher, fila=fila)
    servicos.nsi.abrir_link = abertos.append
    servicos.fabrica_gerador = GeradorFalso
    assert servicos.radar is not None
    servicos.radar.abrir_link = abertos.append
    servicos.radar._hoje = lambda: HOJE
    return abertos


def _analisar_ate_o_material(app: Aplicacao, link: str, salvar: Callable[[str], None], prefixo: str) -> None:
    nsi = app.servicos.nsi
    clicar_em(app, controle(app, "Cole aqui o link da oferta").rect.center)
    digitar(app, link)
    frames(app)
    clicar(app, "Analisar oferta")
    esperar(app, lambda: nsi.estado.fase != "carregando", timeout=LIMITE_S)
    frames(app, 3)
    assert nsi.estado.fase == "sucesso", nsi.estado.fase
    salvar(f"{prefixo}_veredito")
    clicar(app, "Abrir relatório completo")
    frames(app, 3)
    assert app.tela_atual == "relatorios"
    salvar(f"{prefixo}_relatorio")
    app.ir_para("ofertas")
    frames(app, 2)
    antes = len(GeradorFalso.chamadas)
    clicar(app, "Gerar material original")
    frames(app)
    salvar(f"{prefixo}_confirmar_material")
    clicar(app, "Gerar material")
    esperar(app, lambda: nsi.estado.material_status in ("gerado", "com avisos"), timeout=LIMITE_S)
    frames(app, 3)
    assert len(GeradorFalso.chamadas) == antes + 1
    salvar(f"{prefixo}_material")


def fluxo_radar(app: Aplicacao, salvar: Callable[[str], None]) -> dict[str, Any]:
    abertos = preparar(app)
    radar = app.servicos.radar
    nsi = app.servicos.nsi
    app.ir_para("radar")
    frames(app, 2)
    clicar(app, "Atualizar agora")  # coleta automática desligada: explica e não usa rede
    frames(app, 2)
    salvar("e2e_01_radar_modo_assistido")
    radar.pasta_importar.mkdir(parents=True, exist_ok=True)
    shutil.copy(PAGINA_SALVA, radar.pasta_importar / "kiwify.html")
    clicar(app, "Importar página salva")
    esperar(app, lambda: not radar.rodando and radar.estado.fase == "pronto", timeout=LIMITE_S)
    frames(app, 2)
    clicar(app, PRODUTO)
    frames(app, 2)
    salvar("e2e_02_radar_oportunidade")
    assert any(i.produto == PRODUTO and i.classe == "OPORTUNIDADE" for i in radar.ranking())
    assert any(i.produto == PRODUTO for i in nsi.inbox), "a OPORTUNIDADE foi para a Análise de Ofertas"
    app.ir_para("ofertas")
    frames(app, 2)
    _clicar_aba(app, f"Lista ({len(nsi.inbox)})")  # em janelas baixas Etapas e Lista viram abas
    clicar(app, f"{PRODUTO} (Radar)")
    clicar(app, "Abrir anúncios")
    frames(app, 2)
    assert abertos and "facebook.com/ads/library" in abertos[-1]
    salvar("e2e_03_lista_com_sugestao_do_radar")
    _clicar_aba(app, "Etapas")
    _analisar_ate_o_material(app, LINK_ESCOLHIDO, salvar, "e2e_04")
    return {"envios": radar.envios(), "abertos": abertos}


def fluxo_manual(app: Aplicacao, salvar: Callable[[str], None]) -> None:
    clicar(app, "Nova análise")
    frames(app, 2)
    _analisar_ate_o_material(app, LINK_MANUAL, salvar, "e2e_05_manual")
