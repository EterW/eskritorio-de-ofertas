"""Campo de texto com validação inline (mensagem ao lado/abaixo, nunca popup).

``EstadoCampo`` guarda texto, cursor e erro; ``processar`` consome eventos de
teclado (TEXTINPUT, Backspace, Delete, setas, Home/End). O desenho registra o
clique ``foco`` (dado = id) para o app dar foco ao campo.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import pygame

from .. import tema, tokens
from .base import EstadoVisual, Interacao

ALTURA_ROTULO = 20
ALTURA_MENSAGEM = 18
PISCA_HZ = 1.2
Validador = Callable[[str], str | None]


@dataclass(slots=True)
class EstadoCampo:
    texto: str = ""
    cursor: int = 0
    erro: str | None = None
    dica: str = ""
    placeholder: str = ""
    max_len: int = 2048
    validador: Validador | None = None

    def definir(self, texto: str) -> None:
        self.texto = texto[: self.max_len]
        self.cursor = len(self.texto)
        self.erro = None

    def inserir(self, trecho: str) -> None:
        trecho = trecho.replace("\r", " ").replace("\n", " ")
        espaco = self.max_len - len(self.texto)
        trecho = trecho[: max(0, espaco)]
        self.texto = self.texto[: self.cursor] + trecho + self.texto[self.cursor:]
        self.cursor += len(trecho)
        self.erro = None

    def validar(self) -> bool:
        self.erro = self.validador(self.texto) if self.validador else None
        return self.erro is None

    def processar(self, evento: pygame.event.Event) -> bool:
        """Consome um evento de teclado. Devolve True se usou o evento."""
        if evento.type == pygame.TEXTINPUT:
            self.inserir(evento.text)
            return True
        if evento.type != pygame.KEYDOWN:
            return False
        tecla = evento.key
        if tecla == pygame.K_BACKSPACE and self.cursor > 0:
            self.texto = self.texto[: self.cursor - 1] + self.texto[self.cursor:]
            self.cursor -= 1
        elif tecla == pygame.K_DELETE and self.cursor < len(self.texto):
            self.texto = self.texto[: self.cursor] + self.texto[self.cursor + 1:]
        elif tecla == pygame.K_LEFT:
            self.cursor = max(0, self.cursor - 1)
        elif tecla == pygame.K_RIGHT:
            self.cursor = min(len(self.texto), self.cursor + 1)
        elif tecla == pygame.K_HOME:
            self.cursor = 0
        elif tecla == pygame.K_END:
            self.cursor = len(self.texto)
        else:
            return tecla in (pygame.K_BACKSPACE, pygame.K_DELETE)
        self.erro = None
        return True


def altura_campo(com_rotulo: bool = True) -> int:
    return (ALTURA_ROTULO if com_rotulo else 0) + tokens.ALTURA_CAMPO + ALTURA_MENSAGEM


def campo(
    sup: pygame.Surface,
    q: tema.Quadro | None,
    ui: Interacao,
    rect: pygame.Rect,
    estado: EstadoCampo,
    ident: str,
    *,
    rotulo: str | None = None,
    desabilitado: bool = False,
    t: float = 0.0,
) -> pygame.Rect:
    """Desenha rótulo, caixa e mensagem. ``rect`` é a área total; devolve a caixa."""
    y = rect.y
    if rotulo:
        tema.texto(sup, q, rotulo, (rect.x, y), cor="texto_suave", tam=tokens.T_LEGENDA, negrito=True,
                   largura_max=rect.width)
        y += ALTURA_ROTULO
    caixa = pygame.Rect(rect.x, y, rect.width, tokens.ALTURA_CAMPO)
    estado_visual = ui.estado(ident, caixa, desabilitado)
    focado = ui.foco == ident and not desabilitado
    borda = tokens.COR["borda"]
    if estado.erro:
        borda = tokens.COR["perigo"]
    elif focado:
        borda = tokens.COR["destaque"]
    elif estado_visual is EstadoVisual.HOVER:
        borda = tokens.misturar(tokens.COR["borda"], tokens.COR["destaque"], 0.5)
    fundo = tokens.FUNDO_DESABILITADO if desabilitado else tokens.COR["fundo"]
    pygame.draw.rect(sup, fundo, caixa, border_radius=tokens.RAIO_P)
    pygame.draw.rect(sup, borda, caixa, width=tokens.FOCO if focado or estado.erro else tokens.BORDA,
                     border_radius=tokens.RAIO_P)
    _conteudo(sup, q, caixa, estado, focado, desabilitado, t)
    if q is not None:
        q.controle(caixa, "foco", ident, rotulo or ident, not desabilitado)
    mensagem, cor = (estado.erro, "perigo") if estado.erro else (estado.dica, "texto_suave")
    if mensagem:
        tema.texto(sup, q, mensagem, (rect.x, caixa.bottom + 2), cor=cor, tam=tokens.T_LEGENDA,
                   largura_max=rect.width)
    return caixa


def _conteudo(sup: pygame.Surface, q: tema.Quadro | None, caixa: pygame.Rect, estado: EstadoCampo,
              focado: bool, desabilitado: bool, t: float) -> None:
    f = tema.fonte(tokens.T_CORPO)
    interno = caixa.inflate(-2 * tokens.E3, 0)
    anterior = sup.get_clip()
    sup.set_clip(interno.clip(anterior) if anterior else interno)
    ty = caixa.centery - f.get_height() // 2
    if not estado.texto and estado.placeholder:
        sup.blit(f.render(estado.placeholder, True, tokens.TEXTO_DESABILITADO), (interno.x, ty))
        cursor_x = interno.x
        desloc = 0
    else:
        cursor_px = f.size(estado.texto[: estado.cursor])[0]
        desloc = max(0, cursor_px - interno.width + tokens.E2) if focado else 0
        cor = tokens.TEXTO_DESABILITADO if desabilitado else tokens.COR["texto"]
        img = f.render(estado.texto, True, cor)
        sup.blit(img, (interno.x - desloc, ty))
        if q is not None and estado.texto:
            q.textos.append((q.regiao, pygame.Rect(interno.x, ty, min(img.get_width(), interno.width),
                                                   img.get_height()), estado.texto))
        cursor_x = interno.x + cursor_px - desloc
    if focado and math.sin(t * PISCA_HZ * 2 * math.pi) >= 0:
        pygame.draw.line(sup, tokens.COR["destaque"], (cursor_x, caixa.y + tokens.E2),
                         (cursor_x, caixa.bottom - tokens.E2), 2)
    sup.set_clip(anterior)
