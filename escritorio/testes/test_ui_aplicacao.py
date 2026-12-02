"""Janela principal (sem tela): criar, trocar telas, layout nas 3 resoluções, robustez."""

from __future__ import annotations

import itertools
import json
import threading
from pathlib import Path

import pygame
import pytest

from escritorio.config.settings import Settings
from escritorio.testes.apoio_ui import (
    RESOLUCOES,
    clicar,
    clicar_em,
    controle,
    digitar,
    erros_no_log,
    frames,
    montar_app,
    tecla,
)
from escritorio.ui.aplicacao import Aplicacao
from escritorio.ui.componentes import Dialogo
from escritorio.ui.estado import EstadoApp

TELAS = ("escritorio", "ofertas", "radar", "relatorios", "agentes", "configuracoes")


@pytest.fixture()
def app(tmp_path: Path, temp_settings: Settings):
    aplicacao = montar_app(tmp_path, temp_settings)
    yield aplicacao
    aplicacao.encerrar()


def _regioes(app: Aplicacao) -> dict[str, pygame.Rect]:
    lay = app.layout
    assert lay is not None
    regioes = {"topo": lay.topo, "menu": lay.menu, "centro": lay.centro, "inferior": lay.inferior}
    if lay.direito is not None:
        regioes["direito"] = lay.direito
    if lay.chat is not None:
        regioes["chat"] = lay.chat
    return regioes


def test_abre_e_mostra_todas_as_telas(app: Aplicacao) -> None:
    assert app.maquina.atual is EstadoApp.PRONTO
    for ident in TELAS:
        app.ir_para(ident)
        frames(app, 2)
        assert app.tela_atual == ident
        assert app.quadro.controles, ident
    assert erros_no_log(app) == []


def test_menu_lateral_troca_de_tela(app: Aplicacao) -> None:
    clicar(app, "Relatórios")
    assert app.tela_atual == "relatorios"
    assert app.ultima_acao == "Relatórios"


def test_teclas_numericas_trocam_de_tela(app: Aplicacao) -> None:
    for indice, ident in enumerate(TELAS):
        tecla(app, pygame.K_1 + indice)
        assert app.tela_atual == ident


@pytest.mark.parametrize("tamanho", RESOLUCOES)
@pytest.mark.parametrize("ident", TELAS)
def test_layout_sem_corte_nem_sobreposicao(tmp_path: Path, temp_settings: Settings, tamanho: tuple[int, int],
                                           ident: str) -> None:
    app = montar_app(tmp_path, temp_settings, tamanho=tamanho)
    try:
        app.ir_para(ident)
        frames(app, 2)
        janela = pygame.Rect(0, 0, *tamanho)
        regioes = _regioes(app)
        for a, b in itertools.combinations(regioes.values(), 2):
            assert not a.colliderect(b)
        for item in app.quadro.controles:
            assert janela.contains(item.rect), (item.rotulo, item.rect)
            assert regioes[item.regiao].contains(item.rect), (item.regiao, item.rotulo, item.rect)
        for regiao, rect, texto in app.quadro.textos:
            assert regioes[regiao].contains(rect), (regiao, texto, rect)
        for regiao in regioes:
            textos = [(r, t) for reg, r, t in app.quadro.textos if reg == regiao]
            for (ra, ta), (rb, tb) in itertools.combinations(textos, 2):
                assert not ra.inflate(-2, -2).colliderect(rb.inflate(-2, -2)), (regiao, ta, tb)
    finally:
        app.encerrar()


def test_menu_compacto_em_janela_pequena(tmp_path: Path, temp_settings: Settings) -> None:
    app = montar_app(tmp_path, temp_settings, tamanho=(1280, 720))
    try:
        assert app.layout is not None and app.layout.menu_compacto
        app.redimensionar(1600, 900)
        frames(app)
        assert not app.layout.menu_compacto
        assert any(t == "Escritório" for reg, _, t in app.quadro.textos if reg == "menu")
    finally:
        app.encerrar()


def test_excecao_numa_acao_vira_aviso_e_log_sem_fechar(app: Aplicacao, monkeypatch: pytest.MonkeyPatch) -> None:
    tela = app.telas["agentes"]

    def quebra(*_: object) -> bool:
        raise RuntimeError("falha simulada")

    monkeypatch.setattr(tela, "acao", quebra)
    app.ir_para("agentes")
    frames(app)
    app.despachar("agentes:pausar", "diretor")
    frames(app)
    assert app.rodando
    assert any("falha simulada" in t.mensagem and t.detalhes for t in app.toasts.itens)
    assert any("falha simulada" in linha for linha in erros_no_log(app))
    clicar(app, "Ver detalhes")
    assert app.dialogo is not None and "Traceback" in app.dialogo.detalhes


def test_tela_que_quebra_ao_desenhar_mostra_erro_e_recupera(app: Aplicacao, monkeypatch: pytest.MonkeyPatch) -> None:
    tela = app.telas["agentes"]
    original = tela.desenhar
    estado = {"quebrar": True}

    def desenhar(*args: object) -> None:
        if estado["quebrar"]:
            raise ValueError("desenho quebrado")
        original(*args)  # type: ignore[arg-type]

    monkeypatch.setattr(tela, "desenhar", desenhar)
    app.ir_para("agentes")
    frames(app, 3)
    assert len([t for t in app.toasts.itens if "desenho quebrado" in t.mensagem]) == 1  # sem enxurrada
    estado["quebrar"] = False
    clicar(app, "Tentar de novo")
    frames(app)
    assert app.quadro.achar("Tentar de novo") is None


def test_dialogo_e_modal_esc_fecha_enter_confirma(app: Aplicacao) -> None:
    app.ir_para("configuracoes")
    frames(app)
    clicar(app, "Restaurar padrão")
    assert app.dialogo is not None
    menu = app.quadro.achar("Relatórios")
    assert menu is not None
    clicar_em(app, menu.rect.center)  # clique atrás do véu não faz nada
    assert app.tela_atual == "configuracoes" and app.dialogo is not None
    tecla(app, pygame.K_ESCAPE)
    assert app.dialogo is None
    confirmados: list[object] = []
    app.abrir_dialogo(Dialogo("t", "m", "app:tela", "relatorios"))
    frames(app)
    tecla(app, pygame.K_RETURN)
    assert app.tela_atual == "relatorios" and not confirmados


def test_modo_natal_alterna_na_hora(app: Aplicacao) -> None:
    assert app.natal() is True
    clicar(app, "Modo Natal")
    assert app.natal() is False
    assert app.servicos.config.modo_natal() == "desligado"
    clicar(app, "Modo Natal")
    assert app.natal() is True


def test_chat_recolhivel_envia_mensagem(app: Aplicacao) -> None:
    clicar(app, "Abrir chat")
    assert app.prefs.chat_aberto and app.foco == "app:chat"
    digitar(app, "bom dia")
    tecla(app, pygame.K_RETURN)
    mensagens = app.servicos.agentes.estado.mensagens
    assert [m.autor for m in mensagens][:1] == ["voce"]
    assert app.chat.texto == ""
    clicar(app, "Recolher")
    assert not app.prefs.chat_aberto


def test_campo_recebe_foco_e_texto_e_esc_solta(app: Aplicacao) -> None:
    app.ir_para("ofertas")
    frames(app)
    clicar_em(app, controle(app, "Cole aqui o link da oferta").rect.center)
    assert app.foco == "ofertas:url"
    digitar(app, "https://exemplo.com")
    tecla(app, pygame.K_1)  # com foco, número é texto, não troca de tela
    assert app.tela_atual == "ofertas"
    tecla(app, pygame.K_ESCAPE)
    assert app.foco is None


def test_ctrl_n_abre_nova_analise(app: Aplicacao) -> None:
    tecla(app, pygame.K_n, pygame.KMOD_CTRL)
    assert app.tela_atual == "ofertas"
    assert app.foco == "ofertas:url"


def test_encerrar_salva_prefs_e_junta_threads(tmp_path: Path, temp_settings: Settings) -> None:
    app = montar_app(tmp_path, temp_settings, tamanho=(1600, 900))
    liberar = threading.Event()
    app.servicos.executor.submeter("longo", lambda ctl: ctl.evento_cancelar.wait(10))
    app.ir_para("relatorios")
    frames(app)
    assert app.encerrar() is True
    liberar.set()
    assert not any(t.name.startswith("trabalho-") and t.is_alive() for t in threading.enumerate())
    prefs = json.loads((tmp_path / "ui_prefs.json").read_text(encoding="utf-8"))
    assert prefs["tela"] == "relatorios" and prefs["largura"] == 1600
    assert app.encerrar() is True  # idempotente


def test_reabre_na_ultima_tela(tmp_path: Path, temp_settings: Settings) -> None:
    app = montar_app(tmp_path, temp_settings)
    app.ir_para("agentes")
    app.encerrar()
    de_novo = montar_app(tmp_path, temp_settings)
    try:
        assert de_novo.tela_atual == "agentes"
    finally:
        de_novo.encerrar()


def test_tooltip_aparece_em_botao_de_icone(app: Aplicacao, monkeypatch: pytest.MonkeyPatch) -> None:
    natal = controle(app, "Modo Natal")
    app.passo([pygame.event.Event(pygame.MOUSEMOTION, pos=natal.rect.center, rel=(0, 0), buttons=(0, 0, 0))], 1 / 60)
    assert app.quadro.tooltip_em(natal.rect.center) is not None
