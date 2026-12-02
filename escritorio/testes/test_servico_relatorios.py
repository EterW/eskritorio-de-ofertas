"""Serviço de relatórios: filtros por veredito e tipo, busca e segurança de caminho."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from escritorio.servicos.relatorios import FILTRO_TODOS, TIPOS, CaminhoForaDaPasta, ServicoRelatorios


@pytest.fixture()
def pasta(tmp_path: Path) -> Path:
    raiz = tmp_path / "relatorios"
    (raiz / "ofertas").mkdir(parents=True)
    (raiz / "radar").mkdir()
    (raiz / "ofertas" / "a.test_2026-12-01.md").write_text("# a", encoding="utf-8")
    (raiz / "ofertas" / "a.test_2026-12-01.json").write_text(json.dumps({"veredito": {"classe": "VALE TESTAR"}}),
                                                            encoding="utf-8")
    (raiz / "ofertas" / "b.test_2026-12-01.md").write_text("# b", encoding="utf-8")
    (raiz / "radar" / "2026-12-02.md").write_text("# radar", encoding="utf-8")
    (raiz / "relatorio-diario-1.md").write_text("# diário", encoding="utf-8")
    return raiz


def test_filtro_por_tipo(pasta: Path) -> None:
    servico = ServicoRelatorios(pasta, abrir=lambda p: None)
    assert {i.tipo for i in servico.listar()} == {"ofertas", "radar", "diario"}
    assert [i.titulo for i in servico.listar(tipo="radar")] == ["2026-12-02"]
    assert len(servico.listar(tipo="ofertas")) == 2
    assert "radar" in dict(TIPOS)


def test_filtro_por_veredito_e_busca(pasta: Path) -> None:
    servico = ServicoRelatorios(pasta, abrir=lambda p: None)
    assert [i.titulo for i in servico.listar(veredito="VALE TESTAR")] == ["a.test_2026-12-01"]
    assert [i.titulo for i in servico.listar("b.test", FILTRO_TODOS)] == ["b.test_2026-12-01"]


def test_excluir_fora_da_pasta_e_recusado(pasta: Path, tmp_path: Path) -> None:
    fora = tmp_path / "segredo.md"
    fora.write_text("x", encoding="utf-8")
    with pytest.raises(CaminhoForaDaPasta):
        ServicoRelatorios(pasta, abrir=lambda p: None).excluir(fora)
    assert fora.exists()
