"""Fixtures sem internet e sem Telegram/Discord."""

from __future__ import annotations

from pathlib import Path

import pytest

from escritorio.config.settings import Settings
from escritorio.dados.database import create_database
from escritorio.dados.repository import Repository

# Segredos reais do computador (setx) NUNCA entram nos testes: nem são usados, nem aparecem
# em mensagem de erro. Um teste que precise de chave define uma falsa com monkeypatch.setenv.
VARIAVEIS_SECRETAS = (
    "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_API_TOKEN", "DISCORD_WEBHOOK_URL", "EXPLODING_TOPICS_KEY",
    "GROQ_API_KEY", "HOTMART_CLIENT_ID", "HOTMART_CLIENT_SECRET", "META_ACCESS_TOKEN", "SERPAPI_KEY",
    "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "APIFY_TOKEN", "YOUTUBE_API_KEY",
)


@pytest.fixture(autouse=True)
def _sem_segredos_reais(monkeypatch: pytest.MonkeyPatch) -> None:
    for nome in VARIAVEIS_SECRETAS:
        monkeypatch.delenv(nome, raising=False)


@pytest.fixture()
def temp_settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "dados"
    reports_dir = tmp_path / "relatorios"
    assets_dir = tmp_path / "assets"
    settings_file = Path(__file__).resolve().parents[1] / "config" / "settings.json"
    return Settings(
        project_dir=tmp_path,
        data_dir=data_dir,
        reports_dir=reports_dir,
        assets_dir=assets_dir,
        db_path=data_dir / "teste.db",
        log_path=data_dir / "logs" / "teste.log",
        settings_file=settings_file,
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
        agentes_reais_habilitados=False,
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


@pytest.fixture()
def engine(temp_settings: Settings):
    eng = create_database(temp_settings.db_path)
    try:
        yield eng
    finally:
        eng.dispose()


@pytest.fixture()
def repository(engine) -> Repository:
    return Repository(engine)
