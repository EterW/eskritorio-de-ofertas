"""Diálogo modal de confirmação (e de detalhes de erro).

Enquanto aberto, só ele recebe clique (o app desenha um véu por cima do
resto). Esc fecha (= cancelar), Enter confirma. Ações registradas:
``dialogo_confirmar`` e ``dialogo_cancelar``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import pygame

from .. import layout, tema, tokens
from .base import Interacao
from .botao import botao, largura_botao
from .texto_rolavel import EstadoRolagem, texto_rolavel

LARGURA = 520
ALTURA_BASE = 200
ALTURA_DETALHES = 260
ALFA_VEU = 170


@dataclass(slots=True)
class Dialogo:
    titulo: str
    mensagem: str
    acao_confirmar: str = ""
    dado: Any = None
    rotulo_confirmar: str = "Confirmar"
    rotulo_cancelar: str = "Cancelar"
    perigo: bool = False
    detalhes: str = ""
    so_fechar: bool = False  # diálogo informativo: só o botão "Fechar"
    rolagem: EstadoRolagem = field(default_factory=EstadoRolagem)


def desenhar_dialogo(sup: pygame.Surface, q: tema.Quadro | None, ui: Interacao, area: pygame.Rect,
                     dialogo: Dialogo) -> pygame.Rect:
    veu = pygame.Surface(area.size, pygame.SRCALPHA)
    veu.fill((*tokens.COR["fundo"], ALFA_VEU))
    sup.blit(veu, area.topleft)
    f = tema.fonte(tokens.T_CORPO)
    largura = min(LARGURA, area.width - 2 * tokens.E5)
    linhas = tema.quebrar_linhas(f, dialogo.mensagem, largura - 2 * tokens.E5)
    altura = ALTURA_BASE + max(0, len(linhas) - 3) * f.get_linesize()
    if dialogo.detalhes:
        altura += ALTURA_DETALHES
    rect = layout.centralizar((largura, altura), area)
    pygame.draw.rect(sup, tokens.SOMBRA, rect.move(0, 4), border_radius=tokens.RAIO_G)
    pygame.draw.rect(sup, tokens.COR["painel_alto"], rect, border_radius=tokens.RAIO_G)
    borda = tokens.COR["perigo"] if dialogo.perigo else tokens.COR["borda"]
    pygame.draw.rect(sup, borda, rect, width=tokens.BORDA, border_radius=tokens.RAIO_G)

    x, y = rect.x + tokens.E5, rect.y + tokens.E5
    tema.texto(sup, q, dialogo.titulo, (x, y), tam=tokens.T_TITULO, negrito=True, largura_max=rect.width - 2 * tokens.E5)
    y += tokens.T_TITULO + tokens.E4
    for linha in linhas:
        tema.texto(sup, q, linha, (x, y), cor="texto_suave")
        y += f.get_linesize()
    rodape_y = rect.bottom - tokens.E5 - tokens.ALTURA_BOTAO
    if dialogo.detalhes:
        caixa = pygame.Rect(x, y + tokens.E3, rect.width - 2 * tokens.E5, rodape_y - y - 2 * tokens.E3)
        pygame.draw.rect(sup, tokens.COR["fundo"], caixa, border_radius=tokens.RAIO_P)
        texto_rolavel(sup, q, caixa.inflate(-tokens.E3, -tokens.E3), dialogo.detalhes, dialogo.rolagem,
                      "dialogo_detalhes", monoespacado=True)

    direita = rect.right - tokens.E5
    if dialogo.so_fechar:
        w = largura_botao("Fechar")
        botao(sup, q, ui, pygame.Rect(direita - w, rodape_y, w, tokens.ALTURA_BOTAO), "Fechar", "dialogo_cancelar",
              variante="primario")
        return rect
    wc = max(largura_botao(dialogo.rotulo_confirmar), 112)
    confirmar = pygame.Rect(direita - wc, rodape_y, wc, tokens.ALTURA_BOTAO)
    botao(sup, q, ui, confirmar, dialogo.rotulo_confirmar, "dialogo_confirmar",
          variante="perigo" if dialogo.perigo else "primario")
    wx = max(largura_botao(dialogo.rotulo_cancelar), 96)
    botao(sup, q, ui, pygame.Rect(confirmar.x - tokens.E3 - wx, rodape_y, wx, tokens.ALTURA_BOTAO),
          dialogo.rotulo_cancelar, "dialogo_cancelar")
    return rect
