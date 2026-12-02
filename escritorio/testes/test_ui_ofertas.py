"""Tela Análise de Ofertas pela interface (sem tela): link manual do começo ao fim, sem erro visível."""

from __future__ import annotations

import queue
import threading
from pathlib import Path
from typing import Any

import httpx
import pygame
import pytest

from escritorio.config.settings import Settings
from escritorio.ia.nsi_fetcher import FetcherSeguro
from escritorio.orquestrador.nsi_pipeline import PipelineNSI
from escritorio.testes.apoio_ui import (
    AreaTransferencia,
    clicar,
    clicar_em,
    controle,
    digitar,
    erros_no_log,
    esperar,
    frames,
    montar_app,
    montar_servicos,
    tecla,
)
from escritorio.testes.test_nsi_pipeline import HTML_OFERTA
from escritorio.ui.aplicacao import Aplicacao

LINK = "https://oferta.test/curso"


def _fetcher(status: int = 200, html: str = HTML_OFERTA) -> FetcherSeguro:
    return FetcherSeguro(transporte=httpx.MockTransport(lambda r: httpx.Response(status, text=html)),
                         resolver=lambda host: ["93.184.216.34"])


class _Segurado:
    """Pipeline real que espera um sinal antes de rodar (para ver a tela no meio da análise)."""

    def __init__(self, fila: queue.Queue, liberar: threading.Event, status: int = 200) -> None:
        self.real = PipelineNSI(fetcher=_fetcher(status), fila=fila)
        self.cancelamento = self.real.cancelamento
        self.liberar = liberar

    def executar(self, comando: Any) -> Any:
        self.liberar.wait(5)
        self.real.cancelamento = self.cancelamento
        return self.real.executar(comando)


@pytest.fixture()
def area() -> AreaTransferencia:
    return AreaTransferencia()


def _app(tmp_path: Path, settings: Settings, area: AreaTransferencia, fabrica: Any = None) -> Aplicacao:
    servicos = montar_servicos(tmp_path, settings)
    servicos.nsi.fabrica_pipeline = fabrica or (lambda fila: PipelineNSI(fetcher=_fetcher(), fila=fila))
    app = montar_app(tmp_path, settings, servicos=servicos, area=area)
    app.ir_para("ofertas")
    frames(app, 2)
    return app


def _digitar_link(app: Aplicacao, texto: str) -> None:
    clicar_em(app, controle(app, "Cole aqui o link da oferta").rect.center)
    digitar(app, texto)
    frames(app)


def test_validacao_inline_ao_digitar(tmp_path: Path, temp_settings: Settings, area: AreaTransferencia) -> None:
    app = _app(tmp_path, temp_settings, area)
    try:
        _digitar_link(app, "http://127.0.0.1/admin")
        tela = app.telas["ofertas"]
        assert tela.url.erro and "bloqueada" in tela.url.erro  # type: ignore[attr-defined]
        assert any("bloqueada" in t for _, _, t in app.quadro.textos)  # mensagem ao lado do campo
        assert app.dialogo is None  # nunca em popup
        clicar(app, "Analisar oferta")
        assert app.servicos.nsi.estado.fase == "vazio"
    finally:
        app.encerrar()


def test_vazio_so_reclama_ao_analisar(tmp_path: Path, temp_settings: Settings, area: AreaTransferencia) -> None:
    app = _app(tmp_path, temp_settings, area)
    try:
        assert app.telas["ofertas"].url.erro is None  # type: ignore[attr-defined]
        clicar(app, "Analisar oferta")
        assert "Cole o link" in (app.telas["ofertas"].url.erro or "")  # type: ignore[attr-defined]
        assert app.foco == "ofertas:url"
    finally:
        app.encerrar()


def test_colar_link_no_meio_de_um_texto_e_analisar_ate_o_veredito(tmp_path: Path, temp_settings: Settings,
                                                                    area: AreaTransferencia) -> None:
    area.texto = f"olha essa oferta {LINK} que vi no feed"
    app = _app(tmp_path, temp_settings, area)
    try:
        clicar(app, "Colar")
        assert app.telas["ofertas"].url.erro is None  # type: ignore[attr-defined]
        clicar(app, "Analisar oferta")
        esperar(app, lambda: app.servicos.nsi.estado.fase == "sucesso")
        frames(app, 2)
        assert controle(app, "Abrir relatório completo").habilitado
        assert any(t in ("VALE TESTAR", "TESTAR COM CAUTELA", "NÃO VALE", "DADOS INSUFICIENTES")
                   for _, _, t in app.quadro.textos)
        assert erros_no_log(app) == []
        clicar(app, "Abrir relatório completo")
        assert app.tela_atual == "relatorios"
        frames(app, 2)
        assert app.telas["relatorios"].selecionado() is not None  # type: ignore[attr-defined]
    finally:
        app.encerrar()


def test_ctrl_v_cola_mesmo_sem_foco(tmp_path: Path, temp_settings: Settings, area: AreaTransferencia) -> None:
    area.texto = LINK
    app = _app(tmp_path, temp_settings, area)
    try:
        app.ir_para("agentes")
        tecla(app, pygame.K_v, pygame.KMOD_CTRL)
        assert app.tela_atual == "ofertas"
        assert app.telas["ofertas"].url.texto == LINK  # type: ignore[attr-defined]
    finally:
        app.encerrar()


def test_durante_a_analise_botao_desabilitado_agente_destacado_e_cancelar_restaura(
        tmp_path: Path, temp_settings: Settings, area: AreaTransferencia) -> None:
    liberar = threading.Event()
    criados: list[_Segurado] = []

    def fabrica(fila: queue.Queue) -> _Segurado:
        criados.append(_Segurado(fila, liberar))
        return criados[-1]

    app = _app(tmp_path, temp_settings, area, fabrica)
    try:
        _digitar_link(app, LINK)
        clicar(app, "Analisar oferta")
        frames(app, 3)
        assert not controle(app, "Analisar oferta").habilitado  # sem clique duplo
        assert controle(app, "Cancelar").habilitado
        esperar(app, lambda: len(criados) == 1)  # a fábrica roda dentro da thread
        clicar_em(app, controle(app, "Analisar oferta").rect.center)  # clique duplo não faz nada
        frames(app, 2)
        assert len(criados) == 1
        clicar(app, "Cancelar")
        liberar.set()
        esperar(app, lambda: not app.servicos.nsi.rodando)
        frames(app, 2)
        assert app.servicos.nsi.estado.fase == "cancelado"
        assert controle(app, "Analisar oferta").habilitado
        assert controle(app, "Tentar de novo").habilitado
        assert app.servicos.agentes.destaques == {}
    finally:
        liberar.set()
        app.encerrar()


def test_agente_da_etapa_vai_trabalhar_no_escritorio(tmp_path: Path, temp_settings: Settings,
                                                     area: AreaTransferencia) -> None:
    app = _app(tmp_path, temp_settings, area)
    try:
        nsi = app.servicos.nsi
        nsi.estado.etapa_atual = "ESTIMADOR"
        liberar = threading.Event()
        app.servicos.executor.submeter("nsi_analise", lambda ctl: liberar.wait(5))
        frames(app)
        numeros = app.servicos.agentes.agente("numeros")
        assert numeros is not None and numeros["status"] == "TRABALHANDO"
        assert "Estimador" in numeros["current_task"]
        app.ir_para("escritorio")
        frames(app, 2)
        tela = app.telas["escritorio"]
        assert "numeros" in tela.cena._destacados  # type: ignore[attr-defined]
        liberar.set()
    finally:
        app.encerrar()


@pytest.mark.parametrize(("status", "trecho"), [(403, "recusou"), (429, "muitas requisições")])
def test_site_bloqueado_mostra_motivo_sem_popup(tmp_path: Path, temp_settings: Settings, area: AreaTransferencia,
                                                status: int, trecho: str) -> None:
    app = _app(tmp_path, temp_settings, area, lambda fila: PipelineNSI(fetcher=_fetcher(status, "<p>x</p>"), fila=fila))
    try:
        _digitar_link(app, LINK)
        clicar(app, "Analisar oferta")
        esperar(app, lambda: app.servicos.nsi.estado.fase == "erro")
        frames(app, 2)
        assert any(trecho in t for _, _, t in app.quadro.textos) or trecho in app.servicos.nsi.estado.erro
        assert controle(app, "Tentar de novo").habilitado
        assert app.rodando and app.dialogo is None
    finally:
        app.encerrar()


def test_excecao_inesperada_vira_aviso_com_detalhes_e_log(tmp_path: Path, temp_settings: Settings,
                                                          area: AreaTransferencia) -> None:
    def fabrica(fila: queue.Queue) -> PipelineNSI:
        pipeline = PipelineNSI(fetcher=_fetcher(), fila=fila)

        def quebra(*args: object, **kwargs: object) -> object:
            raise RuntimeError("bug no orçamento")

        pipeline.orcamentista.orcamentar = quebra  # type: ignore[method-assign]
        return pipeline

    app = _app(tmp_path, temp_settings, area, fabrica)
    try:
        _digitar_link(app, LINK)
        clicar(app, "Analisar oferta")
        esperar(app, lambda: not app.servicos.nsi.rodando and app.servicos.nsi.estado.fase != "carregando")
        frames(app, 2)
        assert app.rodando
        assert any("bug no orçamento" in t.mensagem and t.detalhes for t in app.toasts.itens)
        assert any("bug no orçamento" in linha for linha in erros_no_log(app))
        clicar(app, "Ver detalhes")
        assert app.dialogo is not None and "Traceback" in app.dialogo.detalhes
    finally:
        app.encerrar()


def test_gerar_material_so_com_confirmacao(tmp_path: Path, temp_settings: Settings, area: AreaTransferencia) -> None:
    app = _app(tmp_path, temp_settings, area)
    chamados: list[Any] = []

    class Gerador:
        async def gerar(self, ficha: Any, **kwargs: Any) -> Any:
            chamados.append(ficha)
            from escritorio.orquestrador.nsi_material import MaterialOriginal
            return MaterialOriginal(formato="video", gancho="g", roteiro=["r"], cta="c", legenda="l")

    app.servicos.fabrica_gerador = Gerador
    try:
        _digitar_link(app, LINK)
        clicar(app, "Analisar oferta")
        esperar(app, lambda: app.servicos.nsi.estado.fase == "sucesso")
        frames(app, 2)
        if not app.servicos.nsi.pode_gerar_material():
            pytest.skip("veredito desta página fixa não permite gerar material")
        clicar(app, "Gerar material original")
        assert app.dialogo is not None and not chamados
        tecla(app, pygame.K_ESCAPE)
        assert not chamados
        clicar(app, "Gerar material original")
        clicar(app, "Gerar material")
        esperar(app, lambda: app.servicos.nsi.estado.material_status in ("gerado", "com avisos"))
        assert len(chamados) == 1
    finally:
        app.encerrar()


def test_lista_de_ofertas_adicionar_analisar_todas(tmp_path: Path, temp_settings: Settings,
                                                   area: AreaTransferencia) -> None:
    app = _app(tmp_path, temp_settings, area)
    try:
        clicar(app, "Lista (0)")  # em 1280x720, Etapas e Lista dividem a coluna em abas
        for link in (LINK, "https://oferta.test/outra"):
            app.telas["ofertas"].url.definir(link)  # type: ignore[attr-defined]
            clicar(app, "Adicionar link")
        assert len(app.servicos.nsi.inbox) == 2
        app.telas["ofertas"].url.definir(LINK)  # type: ignore[attr-defined]
        clicar(app, "Adicionar link")
        assert "já está na lista" in (app.telas["ofertas"].url.erro or "")  # type: ignore[attr-defined]
        clicar(app, "Analisar todas")
        esperar(app, lambda: not app.servicos.nsi.rodando and not app.servicos.nsi.fila, timeout=15)
        frames(app)
        assert all(i.status not in ("na fila", "analisando", "na lista") for i in app.servicos.nsi.inbox)
        assert "oferta.test/curso" in (tmp_path / "ofertas_inbox.txt").read_text(encoding="utf-8")
    finally:
        app.encerrar()


def test_sugestao_do_radar_na_lista_abre_anuncios_em_vez_de_analisar(tmp_path: Path, temp_settings: Settings,
                                                                    area: AreaTransferencia) -> None:
    app = _app(tmp_path, temp_settings, area)
    abertos: list[str] = []
    try:
        nsi = app.servicos.nsi
        nsi.abrir_link = abertos.append
        nsi.adicionar_radar({"produto": "Método Turbo", "link_anuncios": "https://www.facebook.com/ads/library/?q=x"})
        frames(app)
        clicar(app, "Lista (1)")
        clicar(app, "Método Turbo (Radar)")
        clicar(app, "Abrir anúncios")
        assert abertos == ["https://www.facebook.com/ads/library/?q=x"]
        assert not nsi.rodando
    finally:
        app.encerrar()
