"""Paleta, fontes e utilidades de desenho da interface."""

from __future__ import annotations

from functools import lru_cache

import pygame

BASE_WIDTH = 1280
BASE_HEIGHT = 800
OFFICE_WIDTH = 890

COLORS: dict[str, tuple[int, int, int]] = {
    "bg": (17, 22, 34),
    "panel": (28, 35, 52),
    "panel_light": (40, 49, 69),
    "panel_dark": (20, 25, 38),
    "line": (77, 91, 119),
    "text": (235, 239, 248),
    "muted": (157, 170, 194),
    "cyan": (94, 211, 222),
    "blue": (89, 134, 240),
    "green": (82, 202, 126),
    "yellow": (245, 196, 81),
    "red": (239, 94, 103),
    "orange": (242, 139, 75),
    "gray": (128, 141, 164),
    "floor_a": (39, 62, 83),
    "floor_b": (44, 70, 91),
    "wall": (52, 68, 93),
    "desk": (92, 68, 54),
    "screen": (61, 186, 194),
    "paper": (225, 229, 226),
    "white": (255, 255, 255),
    "black": (8, 10, 15),
}

STATUS_COLORS: dict[str, tuple[int, int, int]] = {
    "TRABALHANDO": COLORS["green"],
    "REUNIÃO": COLORS["yellow"],
    "ESPERANDO APROVAÇÃO": COLORS["red"],
    "PARADO": COLORS["gray"],
    "ERRO": COLORS["orange"],
}


@lru_cache(maxsize=32)
def _font(size: int) -> pygame.font.Font:
    try:
        return pygame.font.Font("C:/Windows/Fonts/consolas.ttf", size)
    except OSError:
        return pygame.font.SysFont("consolas, monospace", size)


def font(size: int) -> pygame.font.Font:
    """Fonte de terminal da cena (visual pixel/retrô). Refaz o cache se o pygame reiniciou."""
    if not pygame.font.get_init():
        pygame.font.init()
    f = _font(size)
    try:
        f.size("")
    except pygame.error:
        _font.cache_clear()
        f = _font(size)
    return f


def draw_text(
    surface: pygame.Surface,
    text: str,
    position: tuple[int, int],
    *,
    color: str | tuple[int, int, int] = "text",
    size: int = 14,
    max_width: int | None = None,
    line_height: int | None = None,
) -> int:
    """Desenha texto e devolve a altura usada."""

    rgb = COLORS.get(color, color) if isinstance(color, str) else color
    rendered = font(size).render(text, True, rgb)
    if max_width is None or rendered.get_width() <= max_width:
        surface.blit(rendered, position)
        return rendered.get_height()
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if font(size).size(candidate)[0] <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    height = line_height or size + 4
    for index, line in enumerate(lines):
        surface.blit(font(size).render(line, True, rgb), (position[0], position[1] + index * height))
    return len(lines) * height


def draw_panel(
    surface: pygame.Surface,
    rect: pygame.Rect,
    *,
    fill: str | tuple[int, int, int] = "panel",
    border: str | tuple[int, int, int] = "line",
    width: int = 1,
    radius: int = 0,
) -> None:
    rgb_fill = COLORS.get(fill, fill) if isinstance(fill, str) else fill
    rgb_border = COLORS.get(border, border) if isinstance(border, str) else border
    pygame.draw.rect(surface, rgb_fill, rect, border_radius=radius)
    if width:
        pygame.draw.rect(surface, rgb_border, rect, width=width, border_radius=radius)


def wrap_lines(text: str, width: int, size: int = 13) -> list[str]:
    lines: list[str] = []
    for paragraph in text.splitlines() or [""]:
        words = paragraph.split()
        if not words:
            lines.append("")
            continue
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if font(size).size(candidate)[0] <= width or not current:
                current = candidate
            else:
                lines.append(current)
                current = word
        if current:
            lines.append(current)
    return lines


def money(value: float) -> str:
    return f"R$ {value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
