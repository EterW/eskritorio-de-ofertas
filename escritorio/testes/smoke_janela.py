"""Smoke test headless da janela completa: cena + painel + chat + toast."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pygame
import pygame_gui

from escritorio.ui.app import OfficeApp
from escritorio.ui.theme import BASE_HEIGHT, BASE_WIDTH, COLORS

sys.path.insert(0, str(Path(__file__).resolve().parent))
from smoke_painel import SNAPSHOT


def main() -> int:
    pygame.init()
    pygame.font.init()

    app = OfficeApp.__new__(OfficeApp)
    app.scale = 1.0
    app.window = pygame.display.set_mode((BASE_WIDTH, BASE_HEIGHT))
    app.manager = pygame_gui.UIManager((BASE_WIDTH, BASE_HEIGHT))
    app.snapshot = dict(SNAPSHOT)
    app.messages = [
        {"role": "user", "content": "/coletar 8"},
        {"role": "assistant", "content": "Coleta concluída: 8 ofertas, 5 validadas."},
    ]
    app.pending_chat = False
    app.selected_id = None
    app.agent_logs = []
    app.last_log_refresh = 0.0
    app.hitboxes = []
    app.toast_message = "Coleta concluída: 8 oferta(s), 5 validada(s), 3 rejeitada(s)."
    app.toast_tone = "ok"
    app.toast_until = 1e12
    app.scene = __import__(
        "escritorio.ui.scene", fromlist=["OfficeScene"]
    ).OfficeScene()

    from escritorio.ui.app import OfficeApp as _OA  # noqa: F401
    from escritorio.ui.dashboard import draw_chat_panel, draw_dashboard, draw_toast
    from escritorio.ui.scene import draw_agent_detail

    surface = pygame.Surface((BASE_WIDTH, BASE_HEIGHT))
    surface.fill(COLORS["bg"])
    app.hitboxes = app.scene.draw(surface, app.snapshot, selected_id=None, mouse_pos=None)
    draw_dashboard(surface, app.snapshot)
    draw_chat_panel(surface, app.messages, pending=False)
    draw_agent_detail(surface, None, [])
    draw_toast(surface, app.toast_message, tone=app.toast_tone)

    out = Path(__file__).resolve().parents[2] / "dados" / "smoke_janela.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    pygame.image.save(surface, str(out))
    pygame.quit()
    print(f"janela ok -> {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
