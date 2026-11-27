from __future__ import annotations

import os

import pygame


def test_scene_draws_clickable_agents_without_display():
    os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
    pygame.init()
    pygame.font.init()
    from escritorio.ui.scene import OfficeScene

    surface = pygame.Surface((890, 610))
    snapshot = {
        "agents": [
            {
                "id": "diretor",
                "name": "Diretor",
                "role": "Orquestrador",
                "status": "TRABALHANDO",
                "current_task": "Teste",
                "last_action": "Teste",
                "x": 100,
                "y": 200,
            }
        ]
    }
    hitboxes = OfficeScene().draw(surface, snapshot)
    assert hitboxes
    assert hitboxes[0][0] == "diretor"
    pygame.quit()
