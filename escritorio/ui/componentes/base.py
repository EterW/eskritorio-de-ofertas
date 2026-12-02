"""Estado de interação compartilhado pelos componentes (hover, pressionado, foco).

Os componentes são de desenho imediato: a cada frame recebem a ``Interacao``
(posição do mouse, botão pressionado, id com foco) e decidem o estado visual.
A transição de hover é animada em ``tokens.ANIM_HOVER_MS``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import pygame

from .. import tokens


class EstadoVisual(Enum):
    NORMAL = "normal"
    HOVER = "hover"
    PRESSIONADO = "pressionado"
    FOCO = "foco"
    DESABILITADO = "desabilitado"


@dataclass(slots=True)
class Interacao:
    mouse: tuple[int, int] | None = None
    pressionado: bool = False
    foco: str | None = None
    dt: float = 0.0
    _anim: dict[str, float] = field(default_factory=dict)

    def novo_frame(self, mouse: tuple[int, int] | None, pressionado: bool, dt: float) -> None:
        self.mouse, self.pressionado, self.dt = mouse, pressionado, dt

    def sobre(self, rect: pygame.Rect) -> bool:
        return self.mouse is not None and rect.collidepoint(self.mouse)

    def estado(self, ident: str, rect: pygame.Rect, desabilitado: bool = False) -> EstadoVisual:
        if desabilitado:
            self._anim.pop(ident, None)
            return EstadoVisual.DESABILITADO
        dentro = self.sobre(rect)
        self._animar(ident, dentro)
        if dentro and self.pressionado:
            return EstadoVisual.PRESSIONADO
        if dentro:
            return EstadoVisual.HOVER
        if self.foco == ident:
            return EstadoVisual.FOCO
        return EstadoVisual.NORMAL

    def _animar(self, ident: str, dentro: bool) -> None:
        passo = self.dt * 1000.0 / tokens.ANIM_HOVER_MS if self.dt > 0 else 1.0
        atual = self._anim.get(ident, 0.0)
        alvo = 1.0 if dentro else 0.0
        atual = min(alvo, atual + passo) if alvo > atual else max(alvo, atual - passo)
        if atual <= 0.0:
            self._anim.pop(ident, None)
        else:
            self._anim[ident] = atual

    def progresso_hover(self, ident: str) -> float:
        return self._anim.get(ident, 0.0)


def anel_foco(sup: pygame.Surface, rect: pygame.Rect, raio: int = tokens.RAIO_P) -> None:
    pygame.draw.rect(sup, tokens.COR["destaque"], rect.inflate(tokens.FOCO * 2, tokens.FOCO * 2),
                     width=tokens.FOCO, border_radius=raio + tokens.FOCO)


TONS: dict[str, tokens.Cor] = {
    "neutro": tokens.COR["texto_suave"],
    "info": tokens.COR["destaque"],
    "destaque": tokens.COR["destaque"],
    "sucesso": tokens.COR["sucesso"],
    "alerta": tokens.COR["alerta"],
    "perigo": tokens.COR["perigo"],
    "natal": tokens.COR["natal_vermelho"],
}


def cor_tom(tom: str) -> tokens.Cor:
    return TONS.get(tom, TONS["neutro"])
