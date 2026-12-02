"""Tela Radar sem janela: aviso do modo assistido, importação, ranking, painel do produto e plataformas."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from escritorio.config.settings import Settings
from escritorio.testes.apoio_ui import clicar, controle, digitar, clicar_em, esperar, frames, montar_app, montar_servicos
from escritorio.ui.aplicacao import Aplicacao

FIXTURES = Path(__file__).parent / "fixtures" / "radar"
HOJE = date(2026, 12, 2)


def _app(tmp_path: Path, settings: Settings) -> tuple[Aplicacao, list[str]]:
    servicos = montar_servicos(tmp_path, settings)
    abertos: list[str] = []
    assert servicos.radar is not None
    servicos.radar.abrir_link = abertos.append
    servicos.radar._hoje = lambda: HOJE
    servicos.nsi.abrir_link = abertos.append
    app = montar_app(tmp_path, settings, servicos=servicos)
    app.ir_para("radar")
    frames(app, 2)
    return app, abertos


def _textos(app: Aplicacao) -> str:
    return " ".join(t for _, _, t in app.quadro.textos)


def _importar(app: Aplicacao) -> None:
    radar = app.servicos.radar
    radar.pasta_importar.mkdir(parents=True, exist_ok=True)
    origem = (FIXTURES / "lista_hotmart.html").read_text(encoding="utf-8")
    (radar.pasta_importar / "hotmart.html").write_text(origem, encoding="utf-8")
    clicar(app, "Importar página salva")
    esperar(app, lambda: not radar.rodando and radar.estado.fase == "pronto", timeout=10)
    frames(app, 2)


def test_tela_explica_modo_assistido_e_tem_os_botoes(tmp_path: Path, temp_settings: Settings) -> None:
    app, _ = _app(tmp_path, temp_settings)
    try:
        texto = _textos(app)
        assert "0 reclamações lidas nos últimos 3 dias" in texto
        assert "Cloudflare" in texto
        for rotulo in ("Atualizar agora", "Pausar", "Configurar plataformas", "Importar página salva"):
            controle(app, rotulo)
        clicar(app, "Atualizar agora")
        assert not app.servicos.radar.rodando  # coleta automática desligada: nada de rede
        clicar(app, "Pausar")
        assert app.servicos.radar.pausado
        controle(app, "Retomar")
    finally:
        app.encerrar()


def test_importar_ranking_e_painel_do_produto(tmp_path: Path, temp_settings: Settings) -> None:
    app, abertos = _app(tmp_path, temp_settings)
    try:
        _importar(app)
        assert "3 reclamações lidas nos últimos 3 dias" in _textos(app)
        assert "Última atualização" in _textos(app)
        clicar(app, "Método Turbo")
        texto = _textos(app)
        assert "Reclamações por dia" in texto and "Categorias" in texto
        clicar(app, "Abrir anúncios na Biblioteca")
        assert abertos and "facebook.com/ads/library" in abertos[-1]
        clicar(app, "Abrir reclamações")
        assert "reclameaqui.com.br" in abertos[-1]
        clicar(app, "Analisar oferta")
        assert any(i.produto == "Método Turbo" for i in app.servicos.nsi.inbox)
        assert app.tela_atual == "ofertas"
        app.ir_para("radar")
        frames(app, 2)
        clicar(app, "Método Turbo")
        clicar(app, "Ignorar")
        frames(app, 2)
        assert "Método Turbo" in app.servicos.radar.ignorados
        assert all(c.rotulo != "Método Turbo" for c in app.quadro.controles if c.acao == "radar:sel")
    finally:
        app.encerrar()


def test_filtros_periodo_classe_e_busca(tmp_path: Path, temp_settings: Settings) -> None:
    app, _ = _app(tmp_path, temp_settings)
    try:
        _importar(app)
        clicar(app, "30 dias")
        clicar(app, "Alerta")
        frames(app)
        clicar(app, "Todas")
        clicar_em(app, controle(app, "Buscar produto").rect.center)
        digitar(app, "turbo")
        frames(app, 2)
        produtos = [c.rotulo for c in app.quadro.controles if c.acao == "radar:sel"]
        assert produtos == ["Método Turbo"]
    finally:
        app.encerrar()


def test_configurar_plataformas_adicionar_ativar_remover(tmp_path: Path, temp_settings: Settings) -> None:
    app, _ = _app(tmp_path, temp_settings)
    try:
        clicar(app, "Configurar plataformas")
        clicar_em(app, controle(app, "Nome da plataforma").rect.center)
        digitar(app, "Monetizze")
        clicar_em(app, controle(app, "Slug no Reclame Aqui").rect.center)
        digitar(app, "monetizze")
        clicar(app, "Adicionar plataforma")
        radar = app.servicos.radar
        assert any(p.slug == "monetizze" for p in radar.plataformas())
        frames(app)
        clicar(app, "Ativar Monetizze")
        assert next(p for p in radar.plataformas() if p.slug == "monetizze").ativo
        clicar(app, "Remover Monetizze")
        clicar(app, "Remover")  # confirmação
        assert all(p.slug != "monetizze" for p in radar.plataformas())
    finally:
        app.encerrar()
