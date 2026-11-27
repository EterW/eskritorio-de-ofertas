"""Relatórios locais em HTML e Markdown, sem enviar nada para fora do PC.

Cada relatório registra a origem de cada número. Valores estimados ou
simulados são marcados como tal para nunca parecerem dados reais.
"""

from __future__ import annotations

import html
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..dados.repository import Repository
from .offers import OfferCollector
from .treasury import TreasuryService

STATUS_LABEL = {
    "VALIDADA": "Validada",
    "ENCONTRADA": "Encontrada",
    "REJEITADA": "Rejeitada",
}


@dataclass(slots=True)
class ReportSection:
    """Uma seção do relatório."""

    title: str
    lines: list[str] = field(default_factory=list)
    table: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"title": self.title, "lines": list(self.lines), "table": self.table}


@dataclass(slots=True)
class Report:
    """Relatório completo, pronto para gravar."""

    title: str
    generated_at: datetime
    sections: list[ReportSection] = field(default_factory=list)
    disclaimer: str = (
        "Relatório gerado localmente. Valores simulados são rotulados como "
        "SIMULADO e não representam vendas reais."
    )

    def add(self, section: ReportSection) -> None:
        self.sections.append(section)

    def to_markdown(self) -> str:
        stamp = self.generated_at.astimezone().strftime("%d/%m/%Y %H:%M")
        out = [f"# {self.title}", "", f"_Gerado em {stamp}_", ""]
        for section in self.sections:
            out.append(f"## {section.title}")
            out.append("")
            for line in section.lines:
                out.append(f"- {line}")
            if section.table:
                headers = list(section.table.get("headers", []))
                rows = list(section.table.get("rows", []))
                if headers:
                    out.append("")
                    out.append("| " + " | ".join(headers) + " |")
                    out.append("| " + " | ".join("---" for _ in headers) + " |")
                    for row in rows:
                        out.append("| " + " | ".join(str(cell) for cell in row) + " |")
            out.append("")
        out.append("---")
        out.append(self.disclaimer)
        out.append("")
        return "\n".join(out)

    def to_html(self) -> str:
        stamp = self.generated_at.astimezone().strftime("%d/%m/%Y %H:%M")
        parts = [
            "<!doctype html>",
            '<html lang="pt-BR"><head><meta charset="utf-8">',
            f"<title>{html.escape(self.title)}</title>",
            "<style>",
            "body{font-family:Segoe UI,Arial,sans-serif;background:#111726;color:#e8edf7;margin:0;padding:32px}",
            "main{max-width:1000px;margin:0 auto;background:#182034;border:1px solid #33405c;border-radius:12px;padding:28px}",
            "h1{color:#5ed3de;margin:0 0 6px}h2{color:#f5c451;margin-top:28px;border-bottom:1px solid #33405c;padding-bottom:6px}",
            ".meta{color:#9daac2;font-size:13px}.disclaimer{margin-top:28px;color:#9daac2;border-top:1px solid #33405c;padding-top:12px;font-size:13px}",
            "table{width:100%;border-collapse:collapse;margin-top:10px;font-size:13px}",
            "th,td{border:1px solid #33405c;padding:7px;text-align:left}th{background:#202b45;color:#9fe8ef}",
            "li{margin:4px 0}.tag{display:inline-block;padding:2px 8px;border-radius:10px;font-size:11px;background:#24324d;color:#f5c451}",
            ".sim{color:#f5c451}.ok{color:#52ca7e}.bad{color:#ef5e67}",
            "</style></head><body><main>",
            f"<h1>{html.escape(self.title)}</h1>",
            f'<div class="meta">Gerado localmente em {stamp}</div>',
        ]
        for section in self.sections:
            parts.append(f"<h2>{html.escape(section.title)}</h2>")
            if section.lines:
                parts.append("<ul>")
                for line in section.lines:
                    parts.append(f"<li>{html.escape(line)}</li>")
                parts.append("</ul>")
            table = section.table
            if table:
                headers = list(table.get("headers", []))
                rows = list(table.get("rows", []))
                if headers:
                    parts.append("<table><thead><tr>")
                    for header in headers:
                        parts.append(f"<th>{html.escape(str(header))}</th>")
                    parts.append("</tr></thead><tbody>")
                    for row in rows:
                        parts.append("<tr>")
                        for cell in row:
                            parts.append(f"<td>{html.escape(str(cell))}</td>")
                        parts.append("</tr>")
                    parts.append("</tbody></table>")
        parts.append(f'<div class="disclaimer">{html.escape(self.disclaimer)}</div>')
        parts.append("</main></body></html>")
        return "\n".join(parts)


class ReportService:
    """Monta e grava relatórios no diretório ``relatorios``."""

    def __init__(
        self,
        repository: Repository,
        treasury: TreasuryService,
        collector: OfferCollector,
        reports_dir: Path,
    ) -> None:
        self.repository = repository
        self.treasury = treasury
        self.collector = collector
        self.reports_dir = reports_dir
        self.reports_dir.mkdir(parents=True, exist_ok=True)

    def build_daily(self) -> Report:
        """Relatório do dia: ofertas, caixa, teste ativo e progresso."""

        report = Report(
            title="ESCRITÓRIO DE OFERTAS — Relatório diário",
            generated_at=datetime.now(timezone.utc),
        )

        offers = self.collector.list_offers(limit=25)
        validated = [offer for offer in offers if offer.status == "VALIDADA"]
        report.add(
            ReportSection(
                title="Ofertas",
                lines=[
                    f"{len(offers)} oferta(s) válidas ou em aberto no banco local.",
                    f"{len(validated)} com status VALIDADA.",
                    "Nenhum valor aqui foi coletado da internet nesta fase; "
                    "as ofertas simuladas carregam [SIMULADO] no nome.",
                ],
                table={
                    "headers": ["Oferta", "Nicho", "Preço", "Comissão", "Score", "Status"],
                    "rows": [
                        [
                            offer.name,
                            offer.niche,
                            f"R$ {offer.price:,.2f}",
                            f"R$ {offer.commission:,.2f}",
                            offer.score,
                            STATUS_LABEL.get(offer.status, offer.status),
                        ]
                        for offer in offers[:15]
                    ],
                },
            )
        )

        state = self.treasury.state()
        report.add(
            ReportSection(
                title="Caixa",
                lines=[
                    f"Do bolso: R$ {state.pocket:,.2f} de R$ {state.pocket_cap:,.2f} "
                    f"(livre: R$ {state.pocket_free:,.2f}).",
                    f"A receber: R$ {state.receivable:,.2f}.",
                    f"Disponível: R$ {state.available:,.2f}.",
                    f"Lucro do mês ({state.month}): R$ {state.month_profit:,.2f}.",
                ],
            )
        )

        active = self.treasury.active_test()
        if active is not None:
            progress = self.treasury.progress(active.id)
            report.add(
                ReportSection(
                    title="Teste em andamento",
                    lines=[
                        f"Teste {progress.test_id} da oferta {progress.offer_id}.",
                        f"Dia {progress.day} de {progress.total_days}.",
                        f"Gasto: R$ {progress.spent:,.2f} de R$ {progress.pocket_cap:,.2f} "
                        f"(restam R$ {progress.remaining:,.2f}).",
                        f"Status: {progress.status}.",
                        f"Decisões: dia 2={progress.decision_day_2 or '-'}, "
                        f"dia 4={progress.decision_day_4 or '-'}, "
                        f"dia 7={progress.decision_day_7 or '-'}.",
                    ],
                )
            )
        else:
            report.add(
                ReportSection(
                    title="Teste em andamento",
                    lines=["Nenhum teste ativo no momento."],
                )
            )

        agent_logs: list[str] = []
        for agent_id in ("minerador", "verificador", "professor", "tesoureiro"):
            for item in self.repository.recent_agent_logs(agent_id, limit=3):
                agent_logs.append(f"{agent_id}: {item['message']}")
        report.add(
            ReportSection(
                title="Atividade recente",
                lines=agent_logs or ["Sem atividade registrada ainda."],
            )
        )
        return report

    def save(self, report: Report, *, basename: str = "relatorio") -> dict[str, Path]:
        """Grava o relatório em HTML, Markdown e JSON."""

        stamp = report.generated_at.strftime("%Y%m%d-%H%M%S")
        html_path = self.reports_dir / f"{basename}-{stamp}.html"
        md_path = self.reports_dir / f"{basename}-{stamp}.md"
        json_path = self.reports_dir / f"{basename}-{stamp}.json"

        html_path.write_text(report.to_html(), encoding="utf-8")
        md_path.write_text(report.to_markdown(), encoding="utf-8")
        json_path.write_text(
            json.dumps(
                {
                    "title": report.title,
                    "generated_at": report.generated_at.isoformat(),
                    "sections": [section.to_dict() for section in report.sections],
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        return {"html": html_path, "markdown": md_path, "json": json_path}

    def list_reports(self, limit: int = 20) -> list[dict[str, Any]]:
        files = sorted(
            (p for p in self.reports_dir.glob("*.html") if p.is_file()),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )[:limit]
        return [
            {
                "name": path.stem,
                "path": str(path),
                "size": path.stat().st_size,
                "modified": datetime.fromtimestamp(
                    path.stat().st_mtime, tz=timezone.utc
                ).isoformat(),
            }
            for path in files
        ]
