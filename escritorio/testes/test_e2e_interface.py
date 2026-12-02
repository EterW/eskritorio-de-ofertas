"""Ponta a ponta pela interface: Radar → Análise de Ofertas → veredito → relatório → material; e link manual."""

from __future__ import annotations

from pathlib import Path

from escritorio.config.settings import Settings
from escritorio.orquestrador.radar_distribuicao import DEST_ANALISE, DEST_DIRETOR
from escritorio.testes import apoio_e2e
from escritorio.testes.apoio_ui import erros_no_log, montar_app


def test_fluxo_radar_ate_material_e_link_manual(tmp_path: Path, temp_settings: Settings) -> None:
    app = montar_app(tmp_path, temp_settings)
    capturas: list[Path] = []

    def salvar(nome: str) -> None:
        capturas.append(app.capturar(tmp_path / "capturas" / f"{nome}.png"))

    try:
        resultado = apoio_e2e.fluxo_radar(app, salvar)
        apoio_e2e.fluxo_manual(app, salvar)
        destinos = {(e.destinatario, e.produto) for e in resultado["envios"]}
        assert (DEST_ANALISE, apoio_e2e.PRODUTO) in destinos
        assert any(d == DEST_DIRETOR for d, _ in destinos)
        assert len(capturas) == 11 and all(p.exists() for p in capturas)
        assert erros_no_log(app) == []
        relatorios = list((temp_settings.reports_dir / "ofertas").glob("*.md"))
        assert len(relatorios) >= 2
    finally:
        app.encerrar()
