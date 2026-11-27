"""Smoke test headless do painel: desenha um snapshot completo e salva PNG."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pygame

from escritorio.ui.dashboard import draw_chat_panel, draw_dashboard, draw_toast
from escritorio.ui.theme import BASE_HEIGHT, BASE_WIDTH, COLORS


SNAPSHOT = {
    "agents": [],
    "counters": {
        "active_agents": 7,
        "offers_found_today": 12,
        "validated_offers": 5,
        "month_profit": 640.0,
        "gasto_hoje": 23.5,
        "cpa_7d": 18.2,
        "roas_7d": 2.4,
        "leads_por_etapa": {"lead": 9, "carrinho": 4},
    },
    "cash": {"pocket": 150.0, "receivable": 380.0, "available": 510.0},
    "health": {"message": "Ollama local pronto (qwen3:8b)", "online": True},
    "state": "OPERATIVO",
    "mode": "DEMONSTRAÇÃO",
    "bot": "DESCONECTADO",
    "internet": "LOCAL",
    "monthly_goal": 2000.0,
    "pipeline": {
        "cash": {"pocket": 150.0, "receivable": 380.0, "available": 510.0},
        "goal": {"percent": 32.0},
        "offers": [
            {"id": "abc123", "name": "Curso de Marketing para Infoprodutores", "niche": "marketing",
             "price": 197.0, "commission": 88.0, "score": 82, "status": "VALIDADA"},
            {"id": "def456", "name": "Planilha de Controle Financeiro", "niche": "financas",
             "price": 47.0, "commission": 18.0, "score": 61, "status": "VALIDADA"},
            {"id": "ghi789", "name": "Mentoria de Carreira", "niche": "carreira",
             "price": 497.0, "commission": 120.0, "score": 44, "status": "REVISAR"},
        ],
        "test": {
            "test_id": "t-001", "offer_id": "abc123", "day": 3, "total_days": 7,
            "spent": 42.0, "pocket_cap": 150.0, "status": "EM_ANDAMENTO",
            "decision_day_2": "CONTINUAR", "decision_day_4": None, "decision_day_7": None,
        },
    },
    "messenger": {
        "connected": False,
        "enabled": True,
        "channels": [
            {"channel": "telegram", "configured": False, "enabled": False,
             "detail": "Faltam TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID", "destination_masked": ""},
            {"channel": "discord", "configured": True, "enabled": True,
             "detail": "Webhook configurado", "destination_masked": "***"},
        ],
        "stats": {"PENDENTE": 2, "ENVIADA": 5, "FALHOU": 0, "BLOQUEADA": 0, "total": 7},
    },
    "plan": {
        "day": "2026-11-25", "date": "2026-11-25", "task_count": 11,
        "briefing": "Colete 8 ofertas, valide o funil e mantenha o teto de R$ 150 no teste.",
        "tasks": [],
    },
    "data_sources": {"meta": True, "hotmart_api": False, "serpapi": False, "public": True},
}


def main() -> int:
    pygame.init()
    pygame.font.init()
    surface = pygame.Surface((BASE_WIDTH, BASE_HEIGHT))
    surface.fill(COLORS["bg"])
    draw_dashboard(surface, SNAPSHOT)
    draw_chat_panel(
        surface,
        [
            {"role": "user", "content": "/coletar 8"},
            {"role": "assistant", "content": "Coleta concluída: 8 ofertas, 5 validadas."},
        ],
        pending=False,
    )
    draw_toast(surface, "Coleta concluída: 8 oferta(s), 5 validada(s), 3 rejeitada(s).", tone="ok")
    out = Path(__file__).resolve().parents[2] / "dados" / "smoke_painel.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    pygame.image.save(surface, str(out))
    pygame.quit()
    print(f"painel ok -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
