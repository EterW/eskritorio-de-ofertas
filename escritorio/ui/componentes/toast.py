"""Toasts: avisos empilhados no canto inferior direito, com "Ver detalhes".

O gerenciador guarda os avisos e o tempo de vida; o desenho é imediato.
Ações registradas: ``toast_detalhes`` (dado = id) e ``toast_fechar`` (dado = id).
"""

from __future__ import annotations

import itertools
import time
from collections.abc import Callable
from dataclasses import dataclass

import pygame

from .. import tema, tokens
from .base import Interacao, cor_tom
from .botao import botao, largura_botao

LARGURA = 360
ALTURA_MIN = 56
DURACAO_PADRAO_S = 5.0
DURACAO_COM_DETALHES_S = 12.0
MAX_VISIVEIS = 3


@dataclass(slots=True)
class Toast:
    ident: int
    mensagem: str
    tom: str
    detalhes: str
    expira_em: float


class GerenciadorToasts:
    def __init__(self, relogio: Callable[[], float] = time.monotonic) -> None:
        self._relogio = relogio
        self._ids = itertools.count(1)
        self.itens: list[Toast] = []

    def adicionar(self, mensagem: str, tom: str = "info", detalhes: str = "", segundos: float | None = None) -> Toast:
        duracao = segundos if segundos is not None else (DURACAO_COM_DETALHES_S if detalhes else DURACAO_PADRAO_S)
        toast = Toast(next(self._ids), mensagem, tom, detalhes, self._relogio() + duracao)
        self.itens.append(toast)
        return toast

    def fechar(self, ident: int) -> None:
        self.itens = [t for t in self.itens if t.ident != ident]

    def obter(self, ident: int) -> Toast | None:
        return next((t for t in self.itens if t.ident == ident), None)

    def visiveis(self) -> list[Toast]:
        agora = self._relogio()
        self.itens = [t for t in self.itens if t.expira_em > agora]
        return self.itens[-MAX_VISIVEIS:]

    def desenhar(self, sup: pygame.Surface, q: tema.Quadro | None, ui: Interacao, area: pygame.Rect) -> list[pygame.Rect]:
        rects: list[pygame.Rect] = []
        y = area.bottom - tokens.E4
        f = tema.fonte(tokens.T_CORPO)
        largura = min(LARGURA, area.width - 2 * tokens.E4)
        for toast in reversed(self.visiveis()):
            texto_w = largura - 2 * tokens.E4 - tokens.E3 - 24
            linhas = tema.quebrar_linhas(f, toast.mensagem, texto_w)[:3]
            altura = max(ALTURA_MIN, len(linhas) * f.get_linesize() + 2 * tokens.E3
                         + (tokens.ALTURA_BOTAO + tokens.E2 if toast.detalhes else 0))
            rect = pygame.Rect(area.right - tokens.E4 - largura, y - altura, largura, altura)
            self._um(sup, q, ui, rect, toast, linhas)
            rects.append(rect)
            y = rect.y - tokens.E2
        return rects

    def _um(self, sup: pygame.Surface, q: tema.Quadro | None, ui: Interacao, rect: pygame.Rect, toast: Toast,
            linhas: list[str]) -> None:
        cor = cor_tom(toast.tom)
        pygame.draw.rect(sup, tokens.SOMBRA, rect.move(0, 2), border_radius=tokens.RAIO_G)
        pygame.draw.rect(sup, tokens.COR["painel_alto"], rect, border_radius=tokens.RAIO_G)
        pygame.draw.rect(sup, cor, rect, width=tokens.BORDA, border_radius=tokens.RAIO_G)
        pygame.draw.rect(sup, cor, pygame.Rect(rect.x, rect.y, tokens.E1, rect.height),
                         border_top_left_radius=tokens.RAIO_G, border_bottom_left_radius=tokens.RAIO_G)
        f = tema.fonte(tokens.T_CORPO)
        for i, linha in enumerate(linhas):
            tema.texto(sup, q, linha, (rect.x + tokens.E4, rect.y + tokens.E3 + i * f.get_linesize()))
        fechar = pygame.Rect(rect.right - tokens.E2 - 24, rect.y + tokens.E2, 24, 24)
        botao(sup, q, ui, fechar, "Fechar aviso", "toast_fechar", toast.ident, variante="icone", icone_nome="fechar")
        if toast.detalhes:
            w = largura_botao("Ver detalhes")
            r = pygame.Rect(rect.x + tokens.E4, rect.bottom - tokens.E2 - tokens.ALTURA_BOTAO, w, tokens.ALTURA_BOTAO)
            botao(sup, q, ui, r, "Ver detalhes", "toast_detalhes", toast.ident)
