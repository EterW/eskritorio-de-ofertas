"""Teste de integração end-to-end do pipeline (headless, sem rede real).

Percorre o fluxo completo: aporte -> coleta -> validação -> abertura de teste
-> gasto -> bloqueio do teto -> decisão -> plano -> relatório -> fila de
mensagens -> flush -> snapshot final.
"""

from __future__ import annotations

import asyncio
import os
import queue
import shutil
import sys
import tempfile
import time
from pathlib import Path

import pytest

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from escritorio.config.settings import Settings
from escritorio.dados.database import create_database
from escritorio.dados.repository import Repository
from escritorio.orquestrador.orchestrator import OfficeOrchestrator


def _settings(tmp: Path) -> Settings:
    data_dir = tmp / "dados"
    data_dir.mkdir(exist_ok=True)
    return Settings(
        project_dir=tmp,
        data_dir=data_dir,
        reports_dir=tmp / "relatorios",
        assets_dir=tmp / "assets",
        db_path=data_dir / "teste.db",
        log_path=data_dir / "logs" / "teste.log",
        settings_file=Path("config/settings.json"),
        ollama_host="http://127.0.0.1:11434",
        ollama_url="http://127.0.0.1:11434/api",
        ollama_timeout_seconds=1.0,
        window_width=1280,
        window_height=800,
        min_scale=0.75,
        max_scale=1.5,
        default_scale=1.0,
        monthly_goal=2000.0,
        pocket_cap=150.0,
        simulation_enabled=True,
        log_level="INFO",
        meta_access_token="",
        hotmart_client_id="",
        hotmart_client_secret="",
        serpapi_key="",
        meta_graph_version="v20.0",
        coletores_publicos_habilitados=False,
        coleta_intervalo_min=30,
        coleta_intervalo_max=60,
        agentes_reais_habilitados=False,
        groq_api_key="",
        cloudflare_account_id="",
        cloudflare_api_token="",
        groq_modelo="llama-3.3-70b-versatile",
        cloudflare_modelo="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        ia_modo="automatico",
        ia_ordem=["ollama"],
        ia_provedores_habilitados=["ollama"],
        manual_com_rede_de_seguranca=False,
        ia_saldos={},
        claude_code_max_por_hora=30,
        claude_code_max_por_dia=200,
        roteamento_ia={"chat_diretor": ["ollama"]},
    )


def _drain(events: queue.Queue, event_type: str) -> dict | None:
    """Consome a fila e devolve o último evento do tipo pedido."""

    found = None
    while not events.empty():
        event = events.get_nowait()
        if event.type == event_type:
            found = event.data
    return found


@pytest.mark.asyncio
async def test_pipeline_completo_end_to_end(tmp_path: Path) -> None:
    engine = create_database(tmp_path / "dados" / "teste.db")
    repository = Repository(engine)
    events: queue.Queue = queue.Queue()
    settings = _settings(tmp_path)
    orchestrator = OfficeOrchestrator(repository, settings, events)

    assert orchestrator.start(timeout=10), "orquestrador não iniciou"
    try:
        await asyncio.sleep(1.0)

        # 0) Aporte do dono: habilita o gasto do teste
        orchestrator.deposit_cash("150|aporte inicial")
        await asyncio.sleep(1.0)
        cash = _drain(events, "cash_update")
        assert cash is not None, "sem cash_update"
        assert abs(float(cash["available"]) - 150.0) < 0.01, cash
        assert abs(float(cash["month_profit"])) < 0.01, "aporte não pode virar lucro"

        # 1) Coleta de ofertas
        orchestrator.collect_offers(8)
        await asyncio.sleep(1.2)
        pipeline = _drain(events, "pipeline_report")
        assert pipeline is not None, "sem pipeline_report"
        assert pipeline["total"] >= 1
        assert pipeline["validated"] >= 1
        best = pipeline["best_offer_id"]

        # 2) Abre teste
        orchestrator.start_test(best)
        await asyncio.sleep(1.0)
        test_update = _drain(events, "test_update")
        assert test_update is not None, "sem test_update"
        test_id = test_update["test_id"]

        # 3) Gasto dentro do teto (limite diário = 150/7 = 21.43)
        orchestrator.register_test_spend(f"{test_id}|20|campanha inicial")
        await asyncio.sleep(1.0)
        spend = _drain(events, "test_update")
        assert spend is not None, "sem test_update do gasto"
        assert abs(float(spend["spent"]) - 20.0) < 0.01, spend

        # 4) Gasto acima do teto deve ser bloqueado
        orchestrator.register_test_spend(f"{test_id}|500|estouro")
        await asyncio.sleep(1.0)
        blocked = _drain(events, "chat_reply")
        assert blocked is not None, "gasto estourado não foi bloqueado"
        assert "GASTO_BLOQUEADO" in blocked.get("action", ""), blocked

        # 5) Decisão no dia 2
        orchestrator.decide_test(f"{test_id}|2|CONTINUAR")
        await asyncio.sleep(1.0)
        decision = _drain(events, "test_update")
        assert decision is not None, "sem test_update da decisão"
        assert decision["decision_day_2"] == "CONTINUAR"

        # 6) Plano diário
        orchestrator.request_plan()
        await asyncio.sleep(1.2)
        plan = _drain(events, "plan_ready")
        assert plan is not None, "sem plan_ready"
        assert plan["task_count"] >= 1

        # 7) Relatório
        orchestrator.generate_report()
        await asyncio.sleep(1.2)
        report = _drain(events, "report_ready")
        assert report is not None, "sem report_ready"
        for key in ("html", "markdown", "json"):
            assert Path(report[key]).exists(), f"{key} não existe"

        # 8) Fila de mensagens: enfileira e processa
        orchestrator.queue_message("Relatório diário pronto.", channel="LOCAL")
        await asyncio.sleep(0.8)
        queued = _drain(events, "message_queued")
        assert queued is not None, "sem message_queued"

        orchestrator.flush_messages()
        await asyncio.sleep(1.0)
        flushed = _drain(events, "message_flush")
        assert flushed is not None, "sem message_flush"

        # 9) Snapshot final com tudo populado
        orchestrator.request_snapshot()
        await asyncio.sleep(1.0)
        snapshot = _drain(events, "snapshot")
        assert snapshot is not None, "sem snapshot final"
        assert snapshot["pipeline"]["offers"], "snapshot sem ofertas"
        assert snapshot["pipeline"]["test"], "snapshot sem teste"
        assert snapshot["messenger"]["stats"]["PENDENTE"] >= 1, snapshot["messenger"]
        assert snapshot["plan"], "snapshot sem plano"
    finally:
        orchestrator.stop()
        engine.dispose()


def main() -> int:
    """Executa o fluxo fora do pytest e imprime o passo a passo."""

    async def run() -> None:
        tmp_path = Path(tempfile.mkdtemp(prefix="escritorio-e2e-"))
        engine = None
        try:
            settings = _settings(tmp_path)
            engine = create_database(settings.db_path)
            repository = Repository(engine)
            events: queue.Queue = queue.Queue()
            orchestrator = OfficeOrchestrator(repository, settings, events)
            assert orchestrator.start(timeout=10)
            await asyncio.sleep(1.0)

            orchestrator.deposit_cash("150|aporte inicial")
            await asyncio.sleep(1.0)
            cash = _drain(events, "cash_update")
            assert cash is not None
            print(f"[ok] aporte: disponivel R$ {cash['available']}, lucro R$ {cash['month_profit']}")

            orchestrator.collect_offers(8)
            await asyncio.sleep(1.2)
            pipeline = _drain(events, "pipeline_report")
            assert pipeline is not None
            best = pipeline["best_offer_id"]
            print(f"[ok] coleta: {pipeline['total']} ofertas, {pipeline['validated']} validadas")

            orchestrator.start_test(best)
            await asyncio.sleep(1.0)
            test_update = _drain(events, "test_update")
            assert test_update is not None
            test_id = test_update["test_id"]
            print(f"[ok] teste aberto: {test_id}")

            orchestrator.register_test_spend(f"{test_id}|20|campanha")
            await asyncio.sleep(1.0)
            spend = _drain(events, "test_update")
            assert spend is not None
            print(f"[ok] gasto: R$ {spend['spent']} de {spend['pocket_cap']}")

            orchestrator.register_test_spend(f"{test_id}|500|estouro")
            await asyncio.sleep(1.0)
            blocked = _drain(events, "chat_reply")
            assert blocked is not None
            print(f"[ok] teto bloqueado: {blocked.get('text', '')[:60]}")

            orchestrator.decide_test(f"{test_id}|2|CONTINUAR")
            await asyncio.sleep(1.0)
            assert _drain(events, "test_update") is not None
            print("[ok] decisão dia 2")

            orchestrator.request_plan()
            await asyncio.sleep(1.2)
            plan = _drain(events, "plan_ready")
            assert plan is not None
            print(f"[ok] plano: {plan['task_count']} tarefas")

            orchestrator.generate_report()
            await asyncio.sleep(1.2)
            report = _drain(events, "report_ready")
            assert report is not None
            print(f"[ok] relatorio: {Path(report['html']).name}")

            orchestrator.queue_message("Relatório diário pronto.", channel="LOCAL")
            await asyncio.sleep(0.8)
            assert _drain(events, "message_queued") is not None
            print("[ok] mensagem enfileirada")

            orchestrator.flush_messages()
            await asyncio.sleep(1.0)
            flushed = _drain(events, "message_flush")
            assert flushed is not None
            print(f"[ok] fila processada: {flushed['sent']} enviada(s)")

            orchestrator.stop()
        finally:
            if engine is not None:
                engine.dispose()
            for attempt in range(5):
                try:
                    shutil.rmtree(tmp_path, ignore_errors=False)
                    break
                except PermissionError:
                    time.sleep(0.4 * (attempt + 1))
            else:
                shutil.rmtree(tmp_path, ignore_errors=True)

    asyncio.run(run())
    print("\nE2E OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
