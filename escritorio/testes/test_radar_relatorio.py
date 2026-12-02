"""Relatório diário do Radar e roteamento dos destinatários (Mensageiro pela fila LOCAL do orquestrador)."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from escritorio.orquestrador.radar_analise import Reclamacao, rankear
from escritorio.orquestrador.radar_distribuicao import (
    DEST_ANALISE,
    DEST_MENSAGEIRO,
    DEST_RISCO,
    CaixaAgentes,
    EnvioRadar,
)
from escritorio.orquestrador.radar_relatorio import DadosRelatorioRadar, gravar_relatorio
from escritorio.servicos.container import destinos_radar

HOJE = date(2026, 12, 2)
NOMES = ("Alfa", "Bravo", "Cobalto", "Dínamo", "Eclipse", "Fênix", "Granito", "Horizonte", "Íris", "Jaguar",
         "Kappa", "Lótus", "Magma", "Netuno", "Ônix", "Pulsar", "Quasar", "Rubi", "Safira", "Titã", "Urano",
         "Vórtice", "Xisto", "Yeti", "Zênite")


def _reclamacoes() -> list[Reclamacao]:
    itens = []
    for n, nome in enumerate(NOMES):
        produto = f"Método {nome}"
        for d in range(1 + n % 4):
            itens.append(Reclamacao("Hotmart", f"{produto} - não liberou acesso João 11 99999-0000", produto,
                                    "acesso não liberado", HOJE - timedelta(days=d), "Não respondida",
                                    f"https://www.reclameaqui.com.br/hotmart/x_{n}{d}/"))
    return itens


def test_relatorio_top20_etiquetado_com_limitacoes_e_sem_texto(tmp_path: Path) -> None:
    ranking = rankear(_reclamacoes(), HOJE)
    envio = EnvioRadar(HOJE.isoformat(), DEST_RISCO, "Método Dínamo", "enviado", "")
    rel = gravar_relatorio(tmp_path, DadosRelatorioRadar(HOJE, ranking, 62, 3, ["Hotmart"],
                                                         ["Hotmart: bloqueio (403)"], [envio]))
    assert rel.caminho_md == tmp_path / "radar" / "2026-12-02.md"
    md = rel.caminho_md.read_text(encoding="utf-8")
    linhas_tabela = [linha for linha in md.splitlines() if linha.startswith("| ") and linha[2].isdigit()]
    assert len(linhas_tabela) == 20
    assert all("[medido]" in linha and "[estimado]" in linha for linha in linhas_tabela)
    assert "## Limitações" in md and "Hotmart: bloqueio (403)" in md
    assert "Revisor de Risco · Método Dínamo · enviado" in md
    assert "João" not in md and "99999" not in md  # texto/dado de consumidor nunca vai ao relatório
    dados = json.loads(rel.caminho_json.read_text(encoding="utf-8"))
    assert len(dados["ranking"]) == 20 and dados["total_lidas"] == 62


class _Orquestrador:
    def __init__(self) -> None:
        self.fila: list[tuple[str, str]] = []
        self.flushes = 0

    def queue_message(self, texto: str, channel: str = "LOCAL") -> None:
        self.fila.append((texto, channel))

    def flush_messages(self) -> None:
        self.flushes += 1


class _NSI:
    def __init__(self) -> None:
        self.recebidos: list[dict[str, Any]] = []

    def adicionar_radar(self, payload: dict[str, Any]) -> str | None:
        self.recebidos.append(payload)
        return None


def test_destinos_mensageiro_usa_fila_local_e_analise_vai_para_lista(tmp_path: Path) -> None:
    orq, nsi = _Orquestrador(), _NSI()
    caixa = CaixaAgentes(tmp_path / "caixa.json")
    destinos = destinos_radar(nsi, caixa, orq)  # type: ignore[arg-type]
    destinos[DEST_MENSAGEIRO]({"resumo": "Radar: 2 oportunidades"})
    destinos[DEST_ANALISE]({"produto": "Curso X", "link_anuncios": "https://www.facebook.com/ads/library/?q=x"})
    destinos[DEST_RISCO]({"produto": "Curso Y", "pct_graves": 0.8})
    assert orq.fila == [("Radar: 2 oportunidades", "LOCAL")] and orq.flushes == 1
    assert nsi.recebidos[0]["produto"] == "Curso X"
    assert caixa.de(DEST_RISCO)[0]["conteudo"]["produto"] == "Curso Y"
    sem_orq = destinos_radar(nsi, caixa, None)  # type: ignore[arg-type]
    sem_orq[DEST_MENSAGEIRO]({"resumo": "curto"})
    assert caixa.de(DEST_MENSAGEIRO)[0]["conteudo"]["resumo"] == "curto"
