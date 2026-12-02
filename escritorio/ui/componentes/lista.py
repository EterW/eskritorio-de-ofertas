"""Lista com seleção e rolagem; mostra estado vazio quando não há itens."""

from __future__ import annotations

from dataclasses import dataclass

import pygame

from .. import tema, tokens
from .badge import badge, largura_badge
from .base import Interacao
from .texto_rolavel import ESPESSURA_BARRA

ALTURA_ITEM = 52
ALTURA_ITEM_SIMPLES = 36
PASSO = ALTURA_ITEM
MAX_LINHAS_DICA = 3


@dataclass(slots=True)
class ItemLista:
    ident: str
    titulo: str
    subtitulo: str = ""
    badge_texto: str = ""
    badge_tom: str = "neutro"


@dataclass(slots=True)
class EstadoLista:
    selecionado: str | None = None
    deslocamento: int = 0
    altura_total: int = 0
    altura_visivel: int = 0

    def rolar(self, passos: int) -> None:
        self.deslocamento = max(0, min(max(0, self.altura_total - self.altura_visivel),
                                       self.deslocamento - passos * PASSO))


def estado_vazio(sup: pygame.Surface, q: tema.Quadro | None, rect: pygame.Rect, titulo: str, dica: str = "") -> None:
    f = tema.fonte(tokens.T_SUB, negrito=True)
    y = rect.centery - f.get_height()
    tema.texto(sup, q, titulo, (rect.centerx, y), cor="texto_suave", tam=tokens.T_SUB, negrito=True,
               alinhar="centro", largura_max=rect.width - 2 * tokens.E4)
    if not dica:
        return
    f_dica = tema.fonte(tokens.T_LEGENDA)
    largura = rect.width - 2 * tokens.E4
    linhas = tema.quebrar_linhas(f_dica, dica, largura)
    if len(linhas) > MAX_LINHAS_DICA:
        linhas = [*linhas[: MAX_LINHAS_DICA - 1], " ".join(linhas[MAX_LINHAS_DICA - 1:])]
    dy = y + f.get_linesize() + tokens.E1
    for linha in linhas:
        tema.texto(sup, q, linha, (rect.centerx, dy), cor="texto_suave", tam=tokens.T_LEGENDA, alinhar="centro",
                   largura_max=largura, tooltip=dica if linha is linhas[-1] and len(linhas) == MAX_LINHAS_DICA else None)
        dy += f_dica.get_linesize()


def lista(
    sup: pygame.Surface,
    q: tema.Quadro | None,
    ui: Interacao,
    rect: pygame.Rect,
    itens: list[ItemLista],
    estado: EstadoLista,
    acao: str,
    ident: str,
    *,
    vazio: str = "Nada por aqui ainda.",
    dica_vazio: str = "",
) -> None:
    pygame.draw.rect(sup, tokens.COR["fundo"], rect, border_radius=tokens.RAIO_P)
    pygame.draw.rect(sup, tokens.COR["borda"], rect, width=tokens.BORDA, border_radius=tokens.RAIO_P)
    if not itens:
        estado_vazio(sup, q, rect, vazio, dica_vazio)
        return
    altura = ALTURA_ITEM if any(i.subtitulo for i in itens) else ALTURA_ITEM_SIMPLES
    interno = rect.inflate(-2 * tokens.E1, -2 * tokens.E1)
    estado.altura_total = altura * len(itens)
    estado.altura_visivel = interno.height
    estado.rolar(0)
    if q is not None:
        q.rolavel(rect, ident)
    anterior = sup.get_clip()
    sup.set_clip(interno.clip(anterior) if anterior else interno)
    largura_item = interno.width - (ESPESSURA_BARRA + tokens.E1 if estado.altura_total > interno.height else 0)
    for i, item in enumerate(itens):
        linha = pygame.Rect(interno.x, interno.y + i * altura - estado.deslocamento, largura_item, altura)
        if linha.bottom < interno.y or linha.y > interno.bottom:
            continue
        _item(sup, q, ui, linha, item, item.ident == estado.selecionado, acao, interno)
    sup.set_clip(anterior)
    if estado.altura_total > interno.height:
        trilho = pygame.Rect(interno.right - ESPESSURA_BARRA, interno.y, ESPESSURA_BARRA, interno.height)
        pygame.draw.rect(sup, tokens.TRILHA, trilho, border_radius=ESPESSURA_BARRA // 2)
        h = max(tokens.E5, interno.height * interno.height // estado.altura_total)
        yb = interno.y + (interno.height - h) * estado.deslocamento // max(1, estado.altura_total - interno.height)
        pygame.draw.rect(sup, tokens.COR["texto_suave"], pygame.Rect(trilho.x, yb, ESPESSURA_BARRA, h),
                         border_radius=ESPESSURA_BARRA // 2)


def _item(sup: pygame.Surface, q: tema.Quadro | None, ui: Interacao, linha: pygame.Rect, item: ItemLista,
          selecionado: bool, acao: str, recorte: pygame.Rect) -> None:
    visivel = linha.clip(recorte)
    ui.estado(f"lista:{acao}:{item.ident}", visivel)
    hover = ui.sobre(visivel)
    if selecionado:
        pygame.draw.rect(sup, tokens.misturar(tokens.COR["painel_alto"], tokens.COR["destaque"], 0.22), linha,
                         border_radius=tokens.RAIO_P)
        pygame.draw.rect(sup, tokens.COR["destaque"], pygame.Rect(linha.x, linha.y + tokens.E2, 3,
                                                                  linha.height - 2 * tokens.E2))
    elif hover:
        pygame.draw.rect(sup, tokens.HOVER, linha, border_radius=tokens.RAIO_P)
    x = linha.x + tokens.E3
    direita = linha.right - tokens.E3
    if item.badge_texto:
        bw = largura_badge(item.badge_texto)
        badge(sup, q, (direita, linha.centery - 11), item.badge_texto, item.badge_tom, alinhar_dir=True)
        direita -= bw + tokens.E2
    if item.subtitulo:
        tema.texto(sup, q, item.titulo, (x, linha.y + tokens.E2), negrito=True, largura_max=direita - x)
        tema.texto(sup, q, item.subtitulo, (x, linha.y + tokens.E2 + tokens.T_CORPO + tokens.E2), cor="texto_suave",
                   tam=tokens.T_LEGENDA, largura_max=direita - x)
    else:
        f = tema.fonte(tokens.T_CORPO)
        tema.texto(sup, q, item.titulo, (x, linha.centery - f.get_height() // 2), largura_max=direita - x)
    if q is not None and visivel.height > 0:
        q.controle(visivel, acao, item.ident, item.titulo, True)
