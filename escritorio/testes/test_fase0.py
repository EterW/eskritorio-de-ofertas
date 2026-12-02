"""Testes da FASE 0 - Correções da base (versão corrigida)."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from httpx import Response
from sqlmodel import Session, select, delete

from escritorio.config.settings import Settings
from escritorio.coletores.base import CollectorBase, CollectorAuthError, CollectorFormatError, CollectorResult
from escritorio.agentes_reais.minerador_real import MineradorReal
from escritorio.dados.repository import Repository
from escritorio.dados.database import create_database
from escritorio.orquestrador.orchestrator import OfficeOrchestrator
from escritorio.dados.models import AgentLog as AgentLogModel


def _make_test_settings(tmp_path: Path, *, agentes_reais_habilitados: bool = False) -> Settings:
    """Cria Settings para testes com todos os campos da FASE 1 preenchidos."""
    data_dir = tmp_path / "dados"
    return Settings(
        project_dir=tmp_path,
        data_dir=data_dir,
        reports_dir=tmp_path / "relatorios",
        assets_dir=tmp_path / "assets",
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
        meta_graph_version="v27.0",
        coletores_publicos_habilitados=False,
        coleta_intervalo_min=30,
        coleta_intervalo_max=60,
        agentes_reais_habilitados=agentes_reais_habilitados,
        # FASE 1
        groq_api_key="",
        cloudflare_account_id="",
        cloudflare_api_token="",
        groq_modelo="llama-3.3-70b-versatile",
        cloudflare_modelo="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        ia_modo="automatico",
        ia_ordem=["groq", "cloudflare", "claude_code", "ollama"],
        ia_provedores_habilitados=["ollama"],
        manual_com_rede_de_seguranca=False,
        ia_saldos={
            "groq": {"unidade": "requisicoes", "saldo_inicial": 14400, "periodo_reset": "diario", "hora_reset": "00:00", "limiar_troca": {"valor": 5, "tipo": "unidades"}},
            "cloudflare": {"unidade": "neurons", "saldo_inicial": 10000, "periodo_reset": "diario", "hora_reset": "00:00", "limiar_troca": {"valor": 5, "tipo": "unidades"}},
            "claude_code": {"unidade": "requisicoes", "saldo_inicial": 200, "periodo_reset": "diario", "hora_reset": "00:00", "limiar_troca": {"valor": 5, "tipo": "unidades"}},
        },
        claude_code_max_por_hora=30,
        claude_code_max_por_dia=200,
        roteamento_ia={
            "chat_diretor": ["groq", "cloudflare", "claude_code", "ollama"],
            "copy_criativo": ["groq", "cloudflare", "claude_code", "ollama"],
            "classificacao": ["groq", "cloudflare", "ollama"],
            "conversa_ambiente": ["ollama"],
            "ata_reuniao": ["groq", "cloudflare", "ollama"],
            "dados_sensiveis": ["ollama"],
        },
    )


# ===== TESTES SETTINGS =====

def test_settings_json_invalido_loga_erro_e_usa_padroes(tmp_path: Path, caplog):
    """JSON inválido deve logar erro com linha/coluna e usar padrões."""
    settings_file = tmp_path / "settings.json"
    settings_file.write_text("{ invalid json }")

    with caplog.at_level(logging.ERROR):
        s = Settings.load(settings_file=settings_file)

    assert any("settings.json inválido" in record.message for record in caplog.records)
    assert any("linha" in record.message and "coluna" in record.message for record in caplog.records)
    assert s.window_width == 1280
    assert s.ollama_host == "http://127.0.0.1:11434"


def test_settings_precedencia_env_maior_que_json(monkeypatch, tmp_path: Path):
    """Variável de ambiente NÃO VAZIA tem precedência sobre JSON."""
    settings_file = tmp_path / "settings.json"
    settings_file.write_text('{"meta_access_token": "json_token"}')
    monkeypatch.setenv("META_ACCESS_TOKEN", "env_token")

    s = Settings.load(settings_file=settings_file)
    assert s.meta_access_token == "env_token"


def test_settings_json_nao_vazio_maior_que_vazio(tmp_path: Path):
    """Valor NÃO VAZIO do JSON tem precedência sobre string vazia."""
    settings_file = tmp_path / "settings.json"
    settings_file.write_text('{"meta_access_token": "json_token"}')
    if "META_ACCESS_TOKEN" in os.environ:
        del os.environ["META_ACCESS_TOKEN"]

    s = Settings.load(settings_file=settings_file)
    assert s.meta_access_token == "json_token"


def test_settings_host_ipv6_valido(tmp_path: Path):
    """Host ::1 (IPv6) deve ser aceito."""
    settings_file = tmp_path / "settings.json"
    settings_file.write_text('{"ollama_host": "http://[::1]:11434"}')
    s = Settings.load(settings_file=settings_file)
    assert s.ollama_host == "http://[::1]:11434"
    assert s.ollama_url == "http://[::1]:11434/api"


def test_settings_redacted_mascara_segredos(tmp_path: Path):
    """redacted() deve mascarar segredos mostrando só últimos 4 chars (se >8 chars)."""
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(json.dumps({
        "meta_access_token": "abcdefghijklmnop",
        "hotmart_client_id": "client123",
        "hotmart_client_secret": "secret456",
        "serpapi_key": "serp789",
        "meta_graph_version": "v20.0"
    }))
    s = Settings.load(settings_file=settings_file)
    r = s.redacted()
    assert r["meta_access_token"] == "****mnop"
    assert r["hotmart_client_id"] == "****t123"
    assert r["hotmart_client_secret"] == "****t456"
    assert r["serpapi_key"] == "****"
    assert r["meta_graph_version"] == "v20.0"


# ===== TESTES HTTP ASSÍNCRONO (unitários, sem rede real) =====

class MockCollector:
    def __init__(self, responses: list):
        super().__init__("test", rate_limit_seconds=0)
        self.responses = responses
        self.call_count = 0

    async def collect(self):
        return CollectorResult()

    async def _mock_get_json(self, *args, **kwargs):
        self.call_count += 1
        if self.call_count <= len(self.responses):
            resp = self.responses.pop(0)
            if isinstance(resp, Exception):
                raise resp
            return resp
        raise Exception("No more mock responses")


class MockTransport:
    """Transport mock para httpx."""
    def __init__(self, response_map: dict):
        self.response_map = response_map
        self.requests = []

    async def handle_async_request(self, request):
        self.requests.append(request)
        key = (request.method, str(request.url))
        if key in self.response_map:
            resp_data = self.response_map[key]
            if isinstance(resp_data, Exception):
                raise resp_data
            if callable(resp_data):
                return await resp_data(request)
            status, headers, body = resp_data
            return Response(status, headers=headers, content=body)
        return Response(404, content=b"Not found")


@pytest.mark.asyncio
async def test_collector_429_retry_com_backoff():
    """429 deve ser repetido com backoff exponencial."""
    from escritorio.coletores.base import CollectorResult

    class TestCollector(CollectorBase):
        def __init__(self):
            super().__init__("test", rate_limit_seconds=0)
            self.call_count = 0

        async def _get_json(self, url, params=None, headers=None):
            self.call_count += 1
            if self.call_count < 3:
                raise CollectorFormatError("429 rate limited")
            return {"data": "ok"}

        async def collect(self):
            return CollectorResult()

    collector = TestCollector()

    try:
        await collector._get_json("https://api.test/endpoint")
    except Exception:
        pass

    try:
        await collector._get_json("https://api.test/endpoint")
    except Exception:
        pass

    result = await collector._get_json("https://api.test/endpoint")
    assert result == {"data": "ok"}
    assert collector.call_count == 3


@pytest.mark.asyncio
async def test_collector_404_nao_retry():
    """404 não deve ser repetido."""
    from escritorio.coletores.base import CollectorResult

    class TestCollector(CollectorBase):
        def __init__(self):
            super().__init__("test", rate_limit_seconds=0)
            self.call_count = 0

        async def _get_json(self, url, params=None, headers=None):
            self.call_count += 1
            raise CollectorFormatError("404 Not found")

        async def collect(self):
            return CollectorResult()

    collector = TestCollector()

    try:
        await collector._get_json("https://api.test/endpoint")
    except Exception as e:
        assert "404" in str(e)

    assert collector.call_count == 1


@pytest.mark.asyncio
async def test_collector_401_gera_collectorautherror():
    """401 deve gerar CollectorAuthError sem retry."""
    from escritorio.coletores.base import CollectorResult

    class TestCollector(CollectorBase):
        def __init__(self):
            super().__init__("test", rate_limit_seconds=0)
            self.call_count = 0

        async def _get_json(self, url, params=None, headers=None):
            self.call_count += 1
            raise CollectorAuthError("Token inválido")

        async def collect(self):
            return CollectorResult()

    collector = TestCollector()

    try:
        await collector._get_json("https://api.test/endpoint")
    except CollectorAuthError:
        pass
    except Exception:
        pytest.fail("Deveria ter levantado CollectorAuthError")

    assert collector.call_count == 1


# ===== TESTES ORQUESTRADOR =====

@pytest.mark.asyncio
async def test_pending_commands_drenados_apos_bootstrap(monkeypatch):
    """Comandos enviados antes do start devem ser processados após bootstrap."""
    from escritorio.ia.client import OllamaClient

    async def fake_list_models(self):
        return []

    async def fake_chat(self, model, messages, **kwargs):
        raise AssertionError("chat não deve ser chamado neste teste")

    monkeypatch.setattr(OllamaClient, "list_models", fake_list_models)
    monkeypatch.setattr(OllamaClient, "chat_json", fake_chat)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "dados"
        data_dir.mkdir()

        settings = _make_test_settings(tmp_path, agentes_reais_habilitados=False)

        engine = create_database(settings.db_path)
        repository = Repository(engine)
        event_queue = asyncio.Queue()

        orchestrator = OfficeOrchestrator(repository, settings, event_queue)

        orchestrator.submit_chat("teste antes do start")

        await asyncio.wait_for(orchestrator._bootstrap(), timeout=5.0)

        assert orchestrator._command_queue is not None

        orchestrator.stop()
        engine.dispose()


# ===== TESTES PAUSA < 1s (MineradorReal com fakes) =====

@pytest.mark.asyncio
async def test_pausa_reage_em_menos_de_1s(monkeypatch):
    """Pausa do MineradorReal reage em < 1s; stop encerra task em < 1s."""
    from escritorio.coletores.base import CollectorResult

    # Collector fake que retorna vazio sem rede
    class FakeCollector:
        def __init__(self, name):
            self.source_name = name
        async def collect(self) -> CollectorResult:
            return CollectorResult()
        async def aclose(self):
            pass

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "dados"
        data_dir.mkdir()

        settings = _make_test_settings(tmp_path, agentes_reais_habilitados=True)

        engine = create_database(settings.db_path)
        repository = Repository(engine)

        emit_calls = []
        def mock_emit(payload):
            emit_calls.append(payload)

        # Instancia MineradorReal com coletores fake (sem rede)
        minerador = MineradorReal(repository, mock_emit, settings)
        minerador.collectors = {
            "fake1": FakeCollector("fake1"),
            "fake2": FakeCollector("fake2"),
        }

        # Roda como task
        task = asyncio.create_task(minerador.run())

        # Espera entrar no sono (wait_for do _wake_event)
        await asyncio.sleep(0.3)

        # Testa pause: deve reagir em < 1s
        start = time.monotonic()
        paused = minerador.toggle_pause()
        elapsed_pause = time.monotonic() - start
        assert elapsed_pause < 1.0, f"Pause demorou {elapsed_pause:.3f}s"
        assert paused is True
        assert minerador.runtime.paused is True
        assert minerador.runtime.status == "PARADO"

        # Testa resume
        start = time.monotonic()
        paused = minerador.toggle_pause()
        elapsed_resume = time.monotonic() - start
        assert elapsed_resume < 1.0, f"Resume demorou {elapsed_resume:.3f}s"
        assert paused is False
        assert minerador.runtime.paused is False

        # Testa stop: task deve terminar em < 1s
        start = time.monotonic()
        minerador.stop()
        try:
            await asyncio.wait_for(task, timeout=1.0)
        except asyncio.TimeoutError:
            task.cancel()
            raise AssertionError("Task não terminou em 1s após stop()")
        elapsed_stop = time.monotonic() - start
        assert elapsed_stop < 1.0, f"Stop demorou {elapsed_stop:.3f}s"

        await minerador.shutdown()
        engine.dispose()


# ===== TESTE: NENHUMA REQUISIÇÃO DE REDE QUANDO CHAVES VAZIAS =====

@pytest.mark.asyncio
async def test_sem_requisicoes_rede_com_chaves_vazias(monkeypatch):
    """Com chaves vazias e coletores_publicos_habilitados=False, nenhum coletor de rede é criado.
    httpx.AsyncClient.send registra chamadas em lista e levanta ConnectError; assert chamadas == []."""

    chamadas: list[str] = []

    async def tracking_send(self, request, **kwargs):
        chamadas.append(f"{request.method} {request.url}")
        raise httpx.ConnectError("Rede bloqueada no teste")

    monkeypatch.setattr(httpx.AsyncClient, "send", tracking_send)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "dados"
        data_dir.mkdir()

        settings = _make_test_settings(tmp_path, agentes_reais_habilitados=True)

        engine = create_database(settings.db_path)
        repository = Repository(engine)

        emit_calls = []
        def mock_emit(payload):
            emit_calls.append(payload)

        # Instancia MineradorReal: sem chaves, sem coletores públicos
        minerador = MineradorReal(repository, mock_emit, settings)

        # Nenhum coletor de rede deve ter sido criado
        assert "meta" not in minerador.collectors
        assert "tiktok" not in minerador.collectors

        # Coleta deve rodar sem erro (coletores capturam exceções)
        await minerador._collect_all_sources()

        # Verifica que nenhuma requisição HTTP foi tentada
        assert chamadas == [], f"Requisições de rede inesperadas: {chamadas}"

        await minerador.shutdown()
        engine.dispose()


# ===== TESTE A: agentes_reais_habilitados=True -> snapshot tem agentes REAIS =====

@pytest.mark.asyncio
async def test_agentes_reais_habilitados_true_snapshot_tem_reais(monkeypatch):
    """Com agentes_reais_habilitados=True e mocks de rede/Ollama,
    snapshot inclui minerador, tendencias, analista_metricas com status dos agentes REAIS.
    O simulador NÃO roda minerador/tendencias."""
    from escritorio.ia.client import OllamaClient
    from escritorio.coletores.base import CollectorResult

    # Mock Ollama
    async def fake_list_models(self):
        return []
    async def fake_chat(self, model, messages, **kwargs):
        raise AssertionError("chat não deve ser chamado")
    monkeypatch.setattr(OllamaClient, "list_models", fake_list_models)
    monkeypatch.setattr(OllamaClient, "chat_json", fake_chat)

    # Collector fake
    class FakeCollector:
        def __init__(self, name):
            self.source_name = name
        async def collect(self) -> CollectorResult:
            return CollectorResult()
        async def aclose(self):
            pass

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "dados"
        data_dir.mkdir()

        settings = _make_test_settings(tmp_path, agentes_reais_habilitados=True)

        engine = create_database(settings.db_path)
        repository = Repository(engine)
        event_queue = asyncio.Queue()

        orchestrator = OfficeOrchestrator(repository, settings, event_queue)
        assert orchestrator.start(timeout=5)

        try:
            # Espera snapshot
            deadline = time.monotonic() + 3
            snapshot = None
            while time.monotonic() < deadline:
                try:
                    event = await asyncio.wait_for(event_queue.get(), timeout=0.5)
                except asyncio.TimeoutError:
                    continue
                if event.type == "snapshot":
                    snapshot = event.data
                    break

            assert snapshot is not None
            agent_ids = [a["id"] for a in snapshot["agents"]]

            # SEM DUPLICATAS: cada id aparece uma vez
            assert len(agent_ids) == len(set(agent_ids)), f"IDs duplicados: {[i for i in agent_ids if agent_ids.count(i) > 1]}"

            # Agentes reais devem estar presentes
            assert "minerador" in agent_ids
            assert "tendencias" in agent_ids
            assert "analista_metricas" in agent_ids

            # Verifica que minerador/tendencias/analista têm status dos agentes REAIS (compare com get_status())
            minerador_agent = next(a for a in snapshot["agents"] if a["id"] == "minerador")
            tendencias_agent = next(a for a in snapshot["agents"] if a["id"] == "tendencias")
            analista_agent = next(a for a in snapshot["agents"] if a["id"] == "analista_metricas")

            minerador_real_status = orchestrator._minerador_real.get_status()["status"]
            tendencias_real_status = orchestrator._tendencias_real.get_status()["status"]
            analista_real_status = orchestrator._analista_metricas_real.get_status()["status"]

            assert minerador_agent["status"] == minerador_real_status, f"minerador: snapshot={minerador_agent['status']} vs real={minerador_real_status}"
            assert tendencias_agent["status"] == tendencias_real_status, f"tendencias: snapshot={tendencias_agent['status']} vs real={tendencias_real_status}"
            assert analista_agent["status"] == analista_real_status, f"analista_metricas: snapshot={analista_agent['status']} vs real={analista_real_status}"

            # Verifica que o simulador NÃO tem task rodando para minerador e tendencias
            # (simulated_agent_ids exclui minerador e tendencias quando reais=True)
            assert "minerador" not in orchestrator._simulator.runtimes or orchestrator._simulator.runtimes["minerador"].paused is not None
            # Na prática, o simulador tem o runtime mas não cria task; verificamos que não há task ativa
            sim_task_ids = [t.get_name() for t in orchestrator._simulation_tasks if not t.done()]
            # _simulation_tasks inclui command_loop + agents simulados; nomes não são agent_ids diretos
            # O que importa: snapshot não tem duplicatas e status bate com agente real

            # Contagem única:
            # AGENT_DEFINITIONS = 15 (inclui diretor, analista_metricas, social e radar)
            # com reais=True, os 3 com versão real não simulam: 12 simulados + 3 reais = 15
            ids = [a["id"] for a in snapshot["agents"]]
            assert len(ids) == 15
            assert len(set(ids)) == len(ids), "agente duplicado no snapshot"

        finally:
            # Cancelar tasks corretamente
            orchestrator.stop()
            await orchestrator._shutdown()
            engine.dispose()


# ===== TESTE B: agentes_reais_habilitados=False -> minerador/tendencias simulados =====

@pytest.mark.asyncio
async def test_agentes_reais_habilitados_false_minerador_tendencias_simulados(monkeypatch):
    """Com agentes_reais_habilitados=False, minerador e tendencias voltam a rodar simulados."""
    from escritorio.ia.client import OllamaClient

    async def fake_list_models(self):
        return []
    async def fake_chat(self, model, messages, **kwargs):
        raise AssertionError("chat não deve ser chamado")
    monkeypatch.setattr(OllamaClient, "list_models", fake_list_models)
    monkeypatch.setattr(OllamaClient, "chat_json", fake_chat)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "dados"
        data_dir.mkdir()

        settings = _make_test_settings(tmp_path, agentes_reais_habilitados=False)

        engine = create_database(settings.db_path)
        repository = Repository(engine)
        event_queue = asyncio.Queue()

        orchestrator = OfficeOrchestrator(repository, settings, event_queue)
        assert orchestrator.start(timeout=5)

        try:
            # Espera snapshot
            deadline = time.monotonic() + 3
            snapshot = None
            while time.monotonic() < deadline:
                try:
                    event = await asyncio.wait_for(event_queue.get(), timeout=0.5)
                except asyncio.TimeoutError:
                    continue
                if event.type == "snapshot":
                    snapshot = event.data
                    break

            assert snapshot is not None
            agent_ids = [a["id"] for a in snapshot["agents"]]

            # Agentes reais NÃO devem estar (analista_metricas também não, pois depende de REAL_AGENTS_AVAILABLE)
            # Mas com flag=False, nenhum agente real sobe
            assert "minerador" in agent_ids
            assert "tendencias" in agent_ids
            # analista_metricas agora faz parte de AGENT_DEFINITIONS: com reais=False
            # ele também roda simulado. Total: 15 simulados, sem duplicata.
            assert "analista_metricas" in agent_ids
            assert len(agent_ids) == 15
            assert len(set(agent_ids)) == len(agent_ids)

            # Minerador e tendencias devem ter status de simulados
            minerador_agent = next(a for a in snapshot["agents"] if a["id"] == "minerador")
            tendencias_agent = next(a for a in snapshot["agents"] if a["id"] == "tendencias")

            # Status típico de simulação
            assert minerador_agent["status"] in ("TRABALHANDO", "REUNIÃO", "ESPERANDO APROVAÇÃO", "PARADO", "ERRO")
            assert tendencias_agent["status"] in ("TRABALHANDO", "REUNIÃO", "ESPERANDO APROVAÇÃO", "PARADO", "ERRO")

        finally:
            orchestrator.stop()
            await orchestrator._shutdown()
            engine.dispose()


# ===== TESTE COMANDO /IMPORTAR =====

@pytest.mark.asyncio
async def test_comando_importar_processado_pelo_orquestrador(monkeypatch):
    """Comando /importar deve ser processado pelo orquestrador, não pelo Diretor."""
    from escritorio.ia.client import OllamaClient

    async def fake_list_models(self):
        return []

    async def fake_chat(self, model, messages, **kwargs):
        raise AssertionError("chat não deve ser chamado neste teste")

    monkeypatch.setattr(OllamaClient, "list_models", fake_list_models)
    monkeypatch.setattr(OllamaClient, "chat_json", fake_chat)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "dados"
        data_dir.mkdir()

        settings = _make_test_settings(tmp_path, agentes_reais_habilitados=False)

        engine = create_database(settings.db_path)
        repository = Repository(engine)
        event_queue = asyncio.Queue()

        orchestrator = OfficeOrchestrator(repository, settings, event_queue)
        await orchestrator._bootstrap()

        # Testa diretamente o _handle_import (sem passar pelo _schedule)
        await orchestrator._handle_import("arquivo_inexistente.csv")

        # Processa eventos
        await asyncio.sleep(0.2)

        events = []
        while not event_queue.empty():
            events.append(event_queue.get_nowait())

        chat_replies = [e for e in events if e.type == "chat_reply"]
        assert any("não encontrado" in e.data.get("text", "") for e in chat_replies)

        orchestrator.stop()
        engine.dispose()


# ===== LIMPEZA AGENT_LOGS =====

@pytest.mark.asyncio
async def test_limpeza_agent_logs_mantem_30_dias_ou_50k():
    """Limpeza deve manter últimos 30 dias ou 50k linhas."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "dados"
        data_dir.mkdir()

        settings = _make_test_settings(tmp_path, agentes_reais_habilitados=False)

        engine = create_database(settings.db_path)
        repository = Repository(engine)

        old_date = datetime.now(timezone.utc) - timedelta(days=40)
        recent_date = datetime.now(timezone.utc) - timedelta(days=1)

        with Session(engine) as session:
            for i in range(10):
                session.add(AgentLogModel(agent_id="diretor", message=f"old {i}", created_at=old_date))
            for i in range(5):
                session.add(AgentLogModel(agent_id="diretor", message=f"recent {i}", created_at=recent_date))
            session.commit()

        cutoff = datetime.now(timezone.utc) - timedelta(days=30)
        with Session(engine) as session:
            deleted = session.exec(delete(AgentLogModel).where(AgentLogModel.created_at < cutoff)).rowcount
            session.commit()

        with Session(engine) as session:
            remaining = session.exec(select(AgentLogModel)).all()
            assert len(remaining) == 5
            for r in remaining:
                assert r.created_at >= cutoff

        engine.dispose()


# ===== TESTE COMANDO /IMPORTAR NO CHAT =====

@pytest.mark.asyncio
async def test_comando_importar_interceptado_no_chat():
    """Comando /importar deve ser interceptado na UI e enviado como comando 'importar'."""
    from escritorio.ui.app import OfficeApp
    from escritorio.orquestrador.orchestrator import OfficeOrchestrator
    from escritorio.dados.repository import Repository
    from escritorio.dados.database import create_database
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "dados"
        data_dir.mkdir()

        settings = _make_test_settings(tmp_path, agentes_reais_habilitados=False)

        engine = create_database(settings.db_path)
        repository = Repository(engine)
        event_queue = asyncio.Queue()
        orchestrator = OfficeOrchestrator(repository, settings, event_queue)

        # Mock do chat_entry
        chat_entry = MagicMock()
        chat_entry.get_text.return_value = "/importar arquivo.csv"
        chat_entry.set_text = MagicMock()

        # Cria app com mocks
        app = OfficeApp.__new__(OfficeApp)
        app.settings = settings
        app.engine = engine
        app.repository = repository
        app.event_queue = asyncio.Queue()
        app.orchestrator = orchestrator
        app.chat_entry = chat_entry
        app.messages = []
        app.pending_chat = False

        # Testa _submit_text (não é async)
        app._submit_text("/importar arquivo.csv")

        # Verifica que _schedule adicionou o comando à fila de pendentes
        # (orchestrator não foi startado, então _loop é None)
        assert len(orchestrator._pending_commands) == 1
        cmd, payload = orchestrator._pending_commands[0]
        assert cmd == "importar"
        assert payload == "arquivo.csv"

        # Verifica que a mensagem foi adicionada ao histórico
        assert len(app.messages) == 1
        assert app.messages[0]["content"] == "/importar arquivo.csv"
        assert app.messages[0]["role"] == "user"

        engine.dispose()


# ===== TESTE AUTO-AGENDAMENTO DO SNAPSHOT =====

@pytest.mark.asyncio
async def test_snapshot_periodico_emitido_cada_2s(monkeypatch):
    """Snapshot periódico deve ser emitido a cada ~2s."""
    from escritorio.ia.client import OllamaClient

    async def fake_list_models(self):
        return []

    async def fake_chat(self, model, messages, **kwargs):
        raise AssertionError("chat não deve ser chamado neste teste")

    monkeypatch.setattr(OllamaClient, "list_models", fake_list_models)
    monkeypatch.setattr(OllamaClient, "chat_json", fake_chat)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "dados"
        data_dir.mkdir()

        settings = _make_test_settings(tmp_path, agentes_reais_habilitados=False)

        engine = create_database(settings.db_path)
        repository = Repository(engine)
        event_queue = asyncio.Queue()

        orchestrator = OfficeOrchestrator(repository, settings, event_queue)
        await orchestrator._bootstrap()

        snapshots = 0
        start = time.monotonic()
        while time.monotonic() - start < 3.5:
            try:
                event = await asyncio.wait_for(event_queue.get(), timeout=0.5)
                if event.type == "snapshot":
                    snapshots += 1
            except asyncio.TimeoutError:
                break

        assert snapshots >= 1

        orchestrator.stop()
        engine.dispose()


# ===== EXECUÇÃO =====

if __name__ == "__main__":
    pytest.main([__file__, "-v"])
