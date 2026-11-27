"""Móveis e detalhes do escritório (Fase I2), em pixel art desenhada por código.

Cada função desenha UMA peça a partir da pegada definida em ``planta.py``
(a mesma usada na colisão). Peças com ``t`` têm uma animação leve: vapor do
café, bolhas do bebedouro, luz da impressora. Nada aqui muda o estado do jogo.
"""

from __future__ import annotations

import math
from datetime import datetime

import pygame

from .planta import (
    BEBEDOURO,
    COPA_BALCAO,
    IMPRESSORA,
    MESINHA,
    SOFA,
    TAPETE_DESCANSO,
)

MADEIRA = (120, 86, 62)
MADEIRA_ESCURA = (82, 58, 44)
MADEIRA_CLARA = (148, 108, 78)
METAL = (150, 158, 170)
METAL_ESCURO = (92, 100, 114)
LOMBADAS = ((196, 82, 74), (74, 132, 190), (226, 176, 72), (88, 160, 110), (150, 104, 180), (222, 222, 210))


# ===================================================================== janelas e parede

def periodo_do_dia(hora: int) -> str:
    if 6 <= hora < 17:
        return "dia"
    if 17 <= hora < 19:
        return "tarde"
    return "noite"


CEU = {
    "dia": ((92, 128, 160), (120, 162, 196)),
    "tarde": ((196, 120, 92), (232, 168, 112)),
    "noite": ((22, 30, 56), (36, 46, 82)),
}


def janela(s: pygame.Surface, x: int, y: int, periodo: str) -> None:
    """Janela 46×34 com céu da hora do dia (estrelas à noite)."""
    pygame.draw.rect(s, (64, 82, 110), (x, y, 46, 34))
    alto, baixo = CEU[periodo]
    for i in range(30):
        f = i / 29
        cor = tuple(int(a + (b - a) * f) for a, b in zip(alto, baixo, strict=True))
        pygame.draw.line(s, cor, (x + 2, y + 2 + i), (x + 43, y + 2 + i))
    if periodo == "noite":
        for k in range(3):
            sx = x + 6 + (x * 7 + k * 13) % 34
            sy = y + 5 + (x * 3 + k * 9) % 18
            s.set_at((sx, sy), (230, 230, 200))
    pygame.draw.line(s, (64, 82, 110), (x + 23, y + 2), (x + 23, y + 32))


def relogio_parede(s: pygame.Surface, cx: int, cy: int, agora: datetime) -> None:
    pygame.draw.circle(s, (40, 46, 60), (cx, cy), 15)
    pygame.draw.circle(s, (236, 238, 232), (cx, cy), 13)
    for h in range(12):
        a = math.radians(h * 30)
        pygame.draw.circle(s, (90, 96, 110), (cx + int(10 * math.sin(a)), cy - int(10 * math.cos(a))), 1)
    ah = math.radians((agora.hour % 12 + agora.minute / 60) * 30)
    am = math.radians(agora.minute * 6)
    pygame.draw.line(s, (40, 46, 60), (cx, cy), (cx + int(6 * math.sin(ah)), cy - int(6 * math.cos(ah))), 2)
    pygame.draw.line(s, (40, 46, 60), (cx, cy), (cx + int(9 * math.sin(am)), cy - int(9 * math.cos(am))), 1)
    pygame.draw.circle(s, (210, 80, 70), (cx, cy), 2)


def quadro_metas(s: pygame.Surface, x: int, y: int) -> None:
    """Cartaz de metas na parede: barras subindo (decorativo)."""
    pygame.draw.rect(s, (52, 62, 82), (x, y, 46, 40), border_radius=2)
    pygame.draw.rect(s, (226, 230, 224), (x + 3, y + 3, 40, 34))
    for i, h in enumerate((8, 13, 11, 19, 24)):
        pygame.draw.rect(s, (66, 148, 190) if i < 4 else (88, 170, 110), (x + 7 + i * 7, y + 33 - h, 5, h))
    pygame.draw.line(s, (120, 128, 140), (x + 6, y + 33), (x + 40, y + 33))


def tapetes(s: pygame.Surface) -> None:
    for r, base, borda in ((TAPETE_DESCANSO, (58, 70, 96), (84, 100, 132)),):
        pygame.draw.rect(s, base, r, border_radius=8)
        pygame.draw.rect(s, borda, r.inflate(-8, -8), 2, border_radius=6)


# ===================================================================== peças com profundidade

def copa(s: pygame.Surface, t: float) -> None:
    """Balcão da copa: máquina de café (com vapor), xícaras e potes."""
    r = COPA_BALCAO
    pygame.draw.rect(s, MADEIRA, (r.x, r.y - 14, r.width, 30))
    pygame.draw.rect(s, MADEIRA_CLARA, (r.x - 2, r.y - 18, r.width + 4, 6), border_radius=2)
    pygame.draw.rect(s, MADEIRA_ESCURA, (r.x, r.bottom - 4, r.width, 4))
    for i in range(3):  # portas do armário
        pygame.draw.rect(s, MADEIRA_ESCURA, (r.x + 4 + i * 27, r.y - 9, 24, 20), 1)
    mx = r.x + 8  # máquina de café
    pygame.draw.rect(s, (46, 50, 60), (mx, r.y - 44, 24, 26), border_radius=3)
    pygame.draw.rect(s, (30, 32, 40), (mx + 5, r.y - 30, 14, 10))
    pygame.draw.circle(s, (86, 214, 120) if int(t * 2) % 2 else (40, 120, 70), (mx + 19, r.y - 39), 2)
    pygame.draw.rect(s, (230, 232, 236), (mx + 8, r.y - 25, 8, 6))
    for k in range(3):  # vapor
        fase = (t * 0.8 + k * 0.33) % 1.0
        vx = mx + 12 + int(3 * math.sin((t + k) * 3))
        vy = r.y - 46 - int(fase * 18)
        cor = (200, 206, 214) if fase < 0.6 else (150, 156, 166)
        pygame.draw.circle(s, cor, (vx, vy), 2)
    for i, cor in enumerate(((226, 230, 236), (210, 90, 80), (90, 150, 210))):  # xícaras
        pygame.draw.rect(s, cor, (r.x + 44 + i * 11, r.y - 26, 7, 8), border_radius=1)
    pygame.draw.rect(s, (180, 140, 90), (r.right - 14, r.y - 32, 10, 14), border_radius=2)  # pote


def bebedouro(s: pygame.Surface, t: float) -> None:
    r = BEBEDOURO
    pygame.draw.rect(s, (220, 224, 230), (r.x, r.y - 26, r.width, 34), border_radius=3)
    pygame.draw.rect(s, (170, 176, 186), (r.x, r.y - 26, r.width, 34), 1, border_radius=3)
    pygame.draw.rect(s, (120, 186, 230), (r.x + 2, r.y - 48, r.width - 4, 24), border_radius=5)
    pygame.draw.rect(s, (160, 210, 240), (r.x + 4, r.y - 44, 3, 16))
    fase = (t * 0.5) % 1.0
    pygame.draw.circle(s, (220, 240, 255), (r.centerx + 2, r.y - 28 - int(fase * 16)), 2)
    pygame.draw.rect(s, (60, 66, 80), (r.centerx - 3, r.y - 14, 6, 3))


def estante(s: pygame.Surface, r: pygame.Rect, altura: int = 54) -> None:
    topo = r.bottom - altura
    pygame.draw.rect(s, MADEIRA_ESCURA, (r.x, topo, r.width, altura))
    pygame.draw.rect(s, MADEIRA, (r.x + 2, topo + 2, r.width - 4, altura - 4))
    prateleiras = 3
    vao = (altura - 6) // prateleiras
    for p in range(prateleiras):
        py = topo + 3 + p * vao
        x = r.x + 4
        i = p * 3 + r.x
        while x < r.right - 6:
            w = 3 + (i % 3)
            h = vao - 5 - (i % 4)
            pygame.draw.rect(s, LOMBADAS[i % len(LOMBADAS)], (x, py + vao - 2 - h, w, h))
            x += w + 1
            i += 1
        pygame.draw.rect(s, MADEIRA_ESCURA, (r.x + 2, py + vao - 2, r.width - 4, 2))


def impressora(s: pygame.Surface, t: float) -> None:
    r = IMPRESSORA
    pygame.draw.rect(s, (70, 76, 90), (r.x + 4, r.y - 2, r.width - 8, 14))  # móvel
    pygame.draw.rect(s, (214, 218, 224), (r.x, r.y - 22, r.width, 22), border_radius=3)
    pygame.draw.rect(s, (170, 176, 186), (r.x, r.y - 22, r.width, 22), 1, border_radius=3)
    pygame.draw.rect(s, (60, 64, 76), (r.x + 6, r.y - 17, r.width - 12, 4))
    # a cada ~6 s sai uma folha
    ciclo = (t % 6.0) / 6.0
    if ciclo < 0.35:
        sai = int(ciclo / 0.35 * 10)
        pygame.draw.rect(s, (246, 246, 240), (r.x + 12, r.y - 14 + sai // 2, r.width - 24, 4 + sai))
    luz = (86, 214, 120) if ciclo >= 0.35 else (240, 190, 70)
    pygame.draw.circle(s, luz, (r.right - 6, r.y - 6), 2)


def sofa(s: pygame.Surface) -> None:
    r = SOFA
    pygame.draw.rect(s, (70, 92, 130), (r.x, r.y - 22, r.width, 18), border_radius=6)        # encosto
    pygame.draw.rect(s, (86, 112, 156), (r.x + 4, r.y - 8, r.width - 8, 14), border_radius=4)  # assento
    pygame.draw.line(s, (70, 92, 130), (r.centerx, r.y - 7), (r.centerx, r.y + 5))
    for bx in (r.x, r.right - 10):  # braços
        pygame.draw.rect(s, (62, 82, 118), (bx, r.y - 14, 10, 22), border_radius=4)
    pygame.draw.rect(s, (220, 176, 90), (r.x + 16, r.y - 16, 14, 10), border_radius=3)        # almofada


def mesinha(s: pygame.Surface) -> None:
    r = MESINHA
    pygame.draw.rect(s, MADEIRA_CLARA, (r.x, r.y - 4, r.width, 8), border_radius=3)
    pygame.draw.rect(s, MADEIRA_ESCURA, (r.x + 4, r.y + 4, 4, 8))
    pygame.draw.rect(s, MADEIRA_ESCURA, (r.right - 8, r.y + 4, 4, 8))
    pygame.draw.rect(s, (226, 230, 236), (r.x + 10, r.y - 9, 14, 6))      # revista
    pygame.draw.rect(s, (210, 90, 80), (r.right - 18, r.y - 10, 6, 7))    # caneca


def caneca_com_vapor(s: pygame.Surface, x: int, y: int, t: float) -> None:
    """Caneca na mão de quem está de pausa (sentado, sem trabalhar)."""
    pygame.draw.rect(s, (226, 230, 236), (x, y, 6, 7), border_radius=1)
    pygame.draw.rect(s, (226, 230, 236), (x + 6, y + 2, 2, 3))
    fase = (t * 0.9) % 1.0
    pygame.draw.circle(s, (200, 206, 214), (x + 3 + int(math.sin(t * 4) * 1.5), y - 2 - int(fase * 8)), 1)


def telefone(s: pygame.Surface, x: int, y: int, t: float) -> None:
    """Telefone na orelha, com ondinhas de som."""
    pygame.draw.rect(s, (24, 26, 34), (x - 1, y - 1, 7, 13), border_radius=2)   # contorno
    pygame.draw.rect(s, (232, 234, 238), (x, y, 5, 11), border_radius=2)
    pygame.draw.rect(s, (86, 214, 214), (x + 1, y + 2, 3, 5))                   # tela acesa
    if int(t * 2) % 2:
        pygame.draw.arc(s, (240, 240, 240), (x + 5, y - 1, 8, 12), -1.0, 1.0, 1)
        pygame.draw.arc(s, (200, 200, 200), (x + 7, y - 3, 10, 16), -1.0, 1.0, 1)
