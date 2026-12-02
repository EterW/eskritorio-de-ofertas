"""Radar de Reclamações — relatório diário em ``settings.reports_dir / "radar"``: ``<data>.md`` e ``.json``.

Top 20 do ranking, números etiquetados e a seção Limitações (o que não foi
lido e por quê). Nenhum texto de reclamação e nenhum dado de consumidor: só
produto, plataformas, contagens, categorias e links públicos.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from .radar_analise import ItemRanking
from .radar_distribuicao import EnvioRadar

SUBDIR = "radar"
TOP = 20


@dataclass(slots=True)
class DadosRelatorioRadar:
    hoje: date
    ranking: list[ItemRanking]
    total_lidas: int
    janela_dias: int
    plataformas_lidas: list[str] = field(default_factory=list)
    limitacoes: list[str] = field(default_factory=list)
    envios: list[EnvioRadar] = field(default_factory=list)


@dataclass(slots=True, frozen=True)
class RelatorioRadar:
    caminho_md: Path
    caminho_json: Path


def montar_markdown(d: DadosRelatorioRadar) -> str:
    linhas = [f"# Radar de Reclamações — {d.hoje.isoformat()}", "",
              f"- Reclamações lidas nos últimos {d.janela_dias} dias: {d.total_lidas} [medido]",
              f"- Plataformas com dados: {', '.join(d.plataformas_lidas) or 'nenhuma'}", "",
              f"## Top {TOP}", ""]
    if d.ranking:
        linhas += ["| # | produto | classe | nota | 3 dias | 7 dias | crescimento | % graves | plataformas |",
                   "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for n, i in enumerate(d.ranking[:TOP], start=1):
            linhas.append(
                f"| {n} | {i.produto} | {i.classe} | {i.nota.formatado(casas=1)} | {i.volume_3d.formatado(casas=0)} "
                f"| {i.volume_7d.formatado(casas=0)} | {i.crescimento.formatado(casas=1)} "
                f"| {i.pct_graves.formatado(casas=1)} | {', '.join(i.plataformas)} |")
    else:
        linhas.append("indisponível — nenhuma reclamação lida nesta execução (veja Limitações).")
    linhas += ["", "## O que cada agente recebeu", ""]
    if d.envios:
        linhas += [f"- {e.data} · {e.destinatario} · {e.produto} · {e.status}" for e in d.envios]
    else:
        linhas.append("- Nada enviado hoje (sem novidade ou tudo já enviado).")
    linhas += ["", "## Limitações", ""]
    limitacoes = list(d.limitacoes) + [
        "Contagens são das páginas públicas lidas (no máximo 10 por plataforma por execução), não do total do site.",
        "Crescimento e nota de oportunidade são estimativas pela fórmula do Radar (pesos em "
        "config/radar_reclamacoes.yaml).",
        "Produto extraído do título por regras; títulos sem nome de produto ficam em \"(produto não identificado)\".",
        "Nenhum dado pessoal de consumidor é guardado; o texto das reclamações não sai do Radar.",
    ]
    linhas += [f"- {item}" for item in limitacoes]
    return "\n".join(linhas) + "\n"


def gravar_relatorio(reports_dir: Path, dados: DadosRelatorioRadar) -> RelatorioRadar:
    pasta = Path(reports_dir) / SUBDIR
    pasta.mkdir(parents=True, exist_ok=True)
    md = pasta / f"{dados.hoje.isoformat()}.md"
    js = md.with_suffix(".json")
    md.write_text(montar_markdown(dados), encoding="utf-8")
    conteudo: dict[str, Any] = {
        "data": dados.hoje.isoformat(), "total_lidas": dados.total_lidas, "janela_dias": dados.janela_dias,
        "plataformas_lidas": dados.plataformas_lidas, "ranking": [i.to_dict() for i in dados.ranking[:TOP]],
        "limitacoes": dados.limitacoes, "envios": [asdict(e) for e in dados.envios],
    }
    js.write_text(json.dumps(conteudo, ensure_ascii=False, indent=1), encoding="utf-8")
    return RelatorioRadar(md, js)
