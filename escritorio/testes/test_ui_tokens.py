"""Tokens do design system e tema do pygame_gui derivado deles."""

from __future__ import annotations

import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame  # noqa: E402
import pygame_gui  # noqa: E402

from escritorio.ui import tokens  # noqa: E402

CORES_ESPECIFICACAO = {
    "fundo": "#0F1420",
    "painel": "#171E2E",
    "painel_alto": "#1E2740",
    "borda": "#2A3550",
    "texto": "#E6EAF2",
    "texto_suave": "#8F9BB3",
    "destaque": "#4C8DFF",
    "sucesso": "#2ECC71",
    "alerta": "#F5A524",
    "perigo": "#FF5A5F",
    "natal_vermelho": "#D7263D",
    "natal_verde": "#1B7F4B",
    "natal_dourado": "#F2C14E",
}


def test_treze_cores_da_especificacao() -> None:
    assert set(tokens.CORES_HEX) == set(CORES_ESPECIFICACAO)
    for nome, valor in CORES_ESPECIFICACAO.items():
        assert tokens.CORES_HEX[nome] == valor
        r, g, b = tokens.COR[nome]
        assert f"#{r:02X}{g:02X}{b:02X}" == valor


def test_escalas() -> None:
    assert tokens.ESPACO == (4, 8, 12, 16, 24)
    assert (tokens.RAIO_P, tokens.RAIO_G) == (6, 10)
    assert tokens.TIPO == (12, 14, 16, 20, 28)


def test_tema_pygame_gui_tem_blocos_pedidos() -> None:
    tema = tokens.tema_pygame_gui()
    for chave in ("defaults", "#default_shape_style", "button", "label", "panel", "text_entry_line",
                  "text_box", "selection_list", "window", "tool_tip"):
        assert chave in tema, chave
    cores = tema["defaults"]["colours"]
    assert cores["normal_text"] == CORES_ESPECIFICACAO["texto"]
    assert tema["button"]["prototype"] == "#default_shape_style"


def test_tema_carrega_no_uimanager() -> None:
    pygame.init()
    try:
        pygame.display.set_mode((320, 200))
        manager = pygame_gui.UIManager((320, 200), tokens.tema_pygame_gui())
        manager.update(0.016)
    finally:
        pygame.quit()


def test_misturar_e_hex() -> None:
    assert tokens.misturar((0, 0, 0), (200, 100, 50), 0.5) == (100, 50, 25)
    assert tokens.hex_de((15, 20, 32)) == "#0F1420"
