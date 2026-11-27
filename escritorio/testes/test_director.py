from __future__ import annotations

import asyncio
import tempfile
from pathlib import Path

from escritorio.config.settings import Settings
from escritorio.ia.director import DirectorService
from escritorio.dados.database import create_database
from escritorio.dados.repository import Repository


def test_director_fallback_is_honest():
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        data_dir = tmp_path / "dados"
        data_dir.mkdir()

        settings = Settings(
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
            agentes_reais_habilitados=False,
            groq_api_key="",
            cloudflare_account_id="",
            cloudflare_api_token="",
            groq_modelo="llama-3.3-70b-versatile",
            cloudflare_modelo="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
            ia_modo="automatico",
            ia_ordem=["groq", "cloudflare", "claude_code", "ollama"],
            ia_provedores_habilitados=["ollama"],
            manual_com_rede_de_seguranca=False,
            ia_saldos={},
            claude_code_max_por_hora=30,
            claude_code_max_por_dia=200,
            roteamento_ia={},
        )

        engine = create_database(settings.db_path)
        repository = Repository(engine)

        try:
            service = DirectorService(repository, settings)
            asyncio.run(service.initialize())
            reply = asyncio.run(service.respond("me traga ofertas"))
            assert "não consegui" in reply.resposta.lower()
            assert "Ollama" in reply.resposta or "modelo" in reply.resposta.lower()
            assert len(repository.recent_chat_messages()) == 2
        finally:
            engine.dispose()
