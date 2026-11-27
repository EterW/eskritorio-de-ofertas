"""Configuração central do aplicativo.

Todos os caminhos podem ser redirecionados por variáveis de ambiente, o que
facilita os testes e evita gravar dados dentro da pasta do código.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

BASE_DIR = Path(__file__).resolve().parents[1]
PROJECT_DIR = BASE_DIR.parent

logger = logging.getLogger(__name__)


def _path_from_env(name: str, default: Path) -> Path:
    value = os.getenv(name)
    return Path(value).expanduser().resolve() if value else default


def _secret(json_value: str, env_name: str) -> str:
    """
    Precedência de segredos:
    1. Variável de ambiente NÃO VAZIA
    2. Valor NÃO VAZIO do JSON
    3. String vazia
    """
    env_val = os.getenv(env_name, "").strip()
    if env_val:
        return env_val
    json_val = (json_value or "").strip()
    if json_val:
        return json_val
    return ""


def _previsao_padrao(valor: Any) -> dict[str, float]:
    padrao = {"coleta": 5.0, "filtragem": 1.0, "validacao": 2.0, "score": 1.0, "analise_ia": 20.0}
    if isinstance(valor, dict):
        for chave, segundos in valor.items():
            try:
                if float(segundos) >= 0:
                    padrao[str(chave)] = float(segundos)
            except (TypeError, ValueError):
                continue
    return padrao


@dataclass(frozen=True, slots=True)
class Settings:
    """Configurações imutáveis carregadas na inicialização."""

    project_dir: Path
    data_dir: Path
    reports_dir: Path
    assets_dir: Path
    db_path: Path
    log_path: Path
    settings_file: Path
    ollama_host: str
    ollama_url: str
    ollama_timeout_seconds: float
    window_width: int
    window_height: int
    min_scale: float
    max_scale: float
    default_scale: float
    monthly_goal: float
    pocket_cap: float
    simulation_enabled: bool
    log_level: str
    # API Keys para coletores reais (opcionais, vêm do settings.json ou env)
    meta_access_token: str
    hotmart_client_id: str
    hotmart_client_secret: str
    serpapi_key: str
    # Graph API version (atual: v27.0, conferido em 2026-11-25)
    meta_graph_version: str
    # Novas flags
    coletores_publicos_habilitados: bool
    coleta_intervalo_min: int
    coleta_intervalo_max: int
    # Flag própria para agentes reais (independente de simulation_enabled)
    agentes_reais_habilitados: bool

    # ===== FASE 1 — Provedores de IA =====
    # Chaves de API (env tem prioridade)
    groq_api_key: str
    cloudflare_account_id: str
    cloudflare_api_token: str
    # Modelos
    groq_modelo: str
    cloudflare_modelo: str
    # Configuração de provedores
    ia_modo: str  # "automatico" | "manual"
    ia_ordem: list[str]
    ia_provedores_habilitados: list[str]
    manual_com_rede_de_seguranca: bool
    # Saldo inicial por provedor (exemplos; usuário ajusta no painel)
    ia_saldos: dict[str, dict[str, Any]]
    # Limites locais Claude Code
    claude_code_max_por_hora: int
    claude_code_max_por_dia: int
    # Roteamento por tipo de tarefa
    roteamento_ia: dict[str, list[str]]
    # Previsão "1ª oferta em": segundos por etapa até existir histórico real
    previsao_padrao_s: dict[str, float] = field(default_factory=lambda: {
        "coleta": 5.0, "filtragem": 1.0, "validacao": 2.0, "score": 1.0, "analise_ia": 20.0,
    })
    # Rodada que ESCOLHE a próxima oferta (minutos). Separada da coleta nas APIs
    # (coleta_intervalo_*), que fica mais espaçada para respeitar limites das APIs.
    rodada_intervalo_min: int = 3
    rodada_intervalo_max: int = 8

    @classmethod
    def load(cls, settings_file: Path | None = None) -> "Settings":
        if settings_file is None:
            settings_file = BASE_DIR / "config" / "settings.json"
        data_dir = _path_from_env("ESCRITORIO_DATA_DIR", BASE_DIR / "dados")
        reports_dir = _path_from_env("ESCRITORIO_REPORTS_DIR", BASE_DIR / "relatorios")
        assets_dir = _path_from_env("ESCRITORIO_ASSETS_DIR", BASE_DIR / "assets")
        raw: dict[str, Any] = {}
        if settings_file.exists():
            try:
                raw = json.loads(settings_file.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                logger.error(
                    "settings.json inválido (linha %d, coluna %d): %s. Usando padrões.",
                    exc.lineno, exc.colno, exc.msg
                )
                raw = {}
            except OSError as exc:
                logger.error("Erro lendo settings.json: %s. Usando padrões.", exc)
                raw = {}

        host = str(raw.get("ollama_host", "127.0.0.1:11434")).strip()
        if not host.startswith(("http://", "https://")):
            host = f"http://{host}"
        # Por privacidade, o Ollama deve continuar no próprio computador.
        # Valida hostname via urlsplit para suportar IPv6 (::1)
        parsed = urlsplit(host)
        hostname = parsed.hostname or ""
        allowed_hosts = {"127.0.0.1", "localhost", "::1"}
        if hostname not in allowed_hosts:
            raise ValueError(
                "Ollama deve usar localhost, 127.0.0.1 ou ::1. Nenhum dado será enviado a outro host."
            )

        settings = cls(
            project_dir=PROJECT_DIR,
            data_dir=data_dir,
            reports_dir=reports_dir,
            assets_dir=assets_dir,
            db_path=data_dir / "escritorio.db",
            log_path=data_dir / "logs" / "escritorio.log",
            settings_file=settings_file,
            ollama_host=host,
            ollama_url=host.rstrip("/") + "/api",
            ollama_timeout_seconds=float(raw.get("ollama_timeout_seconds", 120.0)),
            window_width=int(raw.get("window_width", 1280)),
            window_height=int(raw.get("window_height", 800)),
            min_scale=float(raw.get("min_scale", 0.75)),
            max_scale=float(raw.get("max_scale", 1.5)),
            default_scale=float(raw.get("default_scale", 1.0)),
            monthly_goal=float(raw.get("monthly_goal", 2000.0)),
            pocket_cap=float(raw.get("pocket_cap", 150.0)),
            simulation_enabled=bool(raw.get("simulation_enabled", True)),
            log_level=str(raw.get("log_level", "INFO")).upper(),
            meta_access_token=_secret(str(raw.get("meta_access_token", "")), "META_ACCESS_TOKEN"),
            hotmart_client_id=_secret(str(raw.get("hotmart_client_id", "")), "HOTMART_CLIENT_ID"),
            hotmart_client_secret=_secret(str(raw.get("hotmart_client_secret", "")), "HOTMART_CLIENT_SECRET"),
            serpapi_key=_secret(str(raw.get("serpapi_key", "")), "SERPAPI_KEY"),
            meta_graph_version=str(raw.get("meta_graph_version", "v27.0")),
            coletores_publicos_habilitados=bool(raw.get("coletores_publicos_habilitados", False)),
            coleta_intervalo_min=int(raw.get("coleta_intervalo_min", 30)),
            coleta_intervalo_max=int(raw.get("coleta_intervalo_max", 60)),
            rodada_intervalo_min=int(raw.get("rodada_intervalo_min", 3)),
            rodada_intervalo_max=int(raw.get("rodada_intervalo_max", 8)),
            agentes_reais_habilitados=bool(raw.get("agentes_reais_habilitados", True)),
            # FASE 1
            groq_api_key=_secret(str(raw.get("groq_api_key", "")), "GROQ_API_KEY"),
            cloudflare_account_id=_secret(str(raw.get("cloudflare_account_id", "")), "CLOUDFLARE_ACCOUNT_ID"),
            cloudflare_api_token=_secret(str(raw.get("cloudflare_api_token", "")), "CLOUDFLARE_API_TOKEN"),
            groq_modelo=str(raw.get("groq_modelo", "llama-3.3-70b-versatile")),
            cloudflare_modelo=str(raw.get("cloudflare_modelo", "@cf/meta/llama-3.3-70b-instruct-fp8-fast")),
            ia_modo=str(raw.get("ia_modo", "automatico")),
            ia_ordem=list(raw.get("ia_ordem", ["groq", "cloudflare", "claude_code", "ollama"])),
            ia_provedores_habilitados=list(raw.get("ia_provedores_habilitados", ["ollama"])),
            manual_com_rede_de_seguranca=bool(raw.get("manual_com_rede_de_seguranca", False)),
            ia_saldos=dict(raw.get("ia_saldos", {
                "groq": {"unidade": "requisicoes", "saldo_inicial": 14400, "periodo_reset": "diario", "hora_reset": "00:00", "limiar_troca": {"valor": 5, "tipo": "unidades"}},
                "cloudflare": {"unidade": "neurons", "saldo_inicial": 10000, "periodo_reset": "diario", "hora_reset": "00:00", "limiar_troca": {"valor": 5, "tipo": "unidades"}},
                "claude_code": {"unidade": "requisicoes", "saldo_inicial": 200, "periodo_reset": "diario", "hora_reset": "00:00", "limiar_troca": {"valor": 5, "tipo": "unidades"}},
            })),
            claude_code_max_por_hora=int(raw.get("claude_code_max_por_hora", 30)),
            claude_code_max_por_dia=int(raw.get("claude_code_max_por_dia", 200)),
            roteamento_ia=dict(raw.get("roteamento_ia", {
                "chat_diretor": ["groq", "cloudflare", "claude_code", "ollama"],
                "copy_criativo": ["groq", "cloudflare", "claude_code", "ollama"],
                "classificacao": ["groq", "cloudflare", "ollama"],
                "conversa_ambiente": ["ollama"],
                "ata_reuniao": ["groq", "cloudflare", "ollama"],
                "dados_sensiveis": ["ollama"],
            })),
            previsao_padrao_s=_previsao_padrao(raw.get("previsao_padrao_s")),
        )
        settings.ensure_directories()
        settings._log_source_status()
        return settings

    def ensure_directories(self) -> None:
        for directory in (
            self.data_dir,
            self.reports_dir,
            self.assets_dir,
            self.log_path.parent,
        ):
            directory.mkdir(parents=True, exist_ok=True)

    def _log_source_status(self) -> None:
        """Loga uma linha por fonte de dados mostrando se está configurada."""
        sources = [
            ("Meta Ads", self.meta_access_token),
            ("Hotmart API", self.hotmart_client_id and self.hotmart_client_secret),
            ("SerpAPI (Google Trends)", self.serpapi_key),
            ("Coletores públicos (TikTok, Hotmart Marketplace, Google Trends direto)", self.coletores_publicos_habilitados),
        ]
        for name, configured in sources:
            status = "configurado" if configured else "ausente"
            logger.info("%s: %s", name, status)

        # FASE 1 - Provedores de IA
        ia_sources = [
            ("Groq", self.groq_api_key),
            ("Cloudflare Workers AI", self.cloudflare_account_id and self.cloudflare_api_token),
            ("Claude Code", shutil.which("claude") is not None),
            ("Ollama (local)", True),  # Sempre disponível se rodando local
        ]
        for name, configured in ia_sources:
            status = "configurado" if configured else "ausente"
            logger.info("IA %s: %s", name, status)

    def redacted(self) -> dict[str, Any]:
        """Retorna dict seguro para log (segredos mascarados)."""
        def mask(val: str) -> str:
            if not val:
                return ""
            if len(val) <= 8:
                return "****"
            return "****" + val[-4:]

        return {
            "ollama_host": self.ollama_host,
            "ollama_timeout_seconds": self.ollama_timeout_seconds,
            "window_width": self.window_width,
            "window_height": self.window_height,
            "min_scale": self.min_scale,
            "max_scale": self.max_scale,
            "default_scale": self.default_scale,
            "monthly_goal": self.monthly_goal,
            "pocket_cap": self.pocket_cap,
            "simulation_enabled": self.simulation_enabled,
            "log_level": self.log_level,
            "meta_access_token": mask(self.meta_access_token),
            "hotmart_client_id": mask(self.hotmart_client_id),
            "hotmart_client_secret": mask(self.hotmart_client_secret),
            "serpapi_key": mask(self.serpapi_key),
            "meta_graph_version": self.meta_graph_version,
            "coletores_publicos_habilitados": self.coletores_publicos_habilitados,
            "coleta_intervalo_min": self.coleta_intervalo_min,
            "coleta_intervalo_max": self.coleta_intervalo_max,
            "rodada_intervalo_min": self.rodada_intervalo_min,
            "rodada_intervalo_max": self.rodada_intervalo_max,
            "agentes_reais_habilitados": self.agentes_reais_habilitados,
            # FASE 1
            "groq_api_key": mask(self.groq_api_key),
            "cloudflare_account_id": mask(self.cloudflare_account_id),
            "cloudflare_api_token": mask(self.cloudflare_api_token),
            "groq_modelo": self.groq_modelo,
            "cloudflare_modelo": self.cloudflare_modelo,
            "ia_modo": self.ia_modo,
            "ia_ordem": self.ia_ordem,
            "ia_provedores_habilitados": self.ia_provedores_habilitados,
            "manual_com_rede_de_seguranca": self.manual_com_rede_de_seguranca,
            "ia_saldos": self.ia_saldos,
            "claude_code_max_por_hora": self.claude_code_max_por_hora,
            "claude_code_max_por_dia": self.claude_code_max_por_dia,
            "roteamento_ia": self.roteamento_ia,
        }


_cached_settings: Settings | None = None


def get_settings() -> Settings:
    """Devolve uma instância única das configurações."""

    global _cached_settings
    if _cached_settings is None:
        _cached_settings = Settings.load()
    return _cached_settings
