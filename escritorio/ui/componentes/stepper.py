"""Stepper de etapas: pendente, rodando (animado), ok, erro e cancelado."""

from __future__ import annotations

import math
from dataclasses import dataclass

import pygame

from .. import tema, tokens

PENDENTE, RODANDO, OK, ERRO, CANCELADO = "pendente", "rodando", "ok", "erro", "cancelado"
COR_STATUS: dict[str, tokens.Cor] = {
    PENDENTE: tokens.COR["texto_suave"],
    RODANDO: tokens.COR["destaque"],
    OK: tokens.COR["sucesso"],
    ERRO: tokens.COR["perigo"],
    CANCELADO: tokens.COR["alerta"],
}
RAIO_BOLA = 9
ALTURA_LINHA = 30
VELOCIDADE_PULSO = 6.0


@dataclass(slots=True)
class Etapa:
    nome: str
    status: str = PENDENTE
    mensagem: str = ""


def altura_stepper(qtd: int) -> int:
    return qtd * ALTURA_LINHA


def _bola(sup: pygame.Surface, centro: tuple[int, int], status: str, t: float) -> None:
    x, cy = centro
    cor = COR_STATUS.get(status, COR_STATUS[PENDENTE])
    if status == RODANDO:
        pulso = 0.5 + 0.5 * math.sin(t * VELOCIDADE_PULSO)
        pygame.draw.circle(sup, tokens.misturar(tokens.COR["painel"], cor, 0.3 + 0.4 * pulso), centro, RAIO_BOLA + 3)
    if status == PENDENTE:
        pygame.draw.circle(sup, cor, centro, RAIO_BOLA, 2)
        return
    pygame.draw.circle(sup, cor, centro, RAIO_BOLA)
    escuro = tokens.COR["fundo"]
    if status == OK:
        pygame.draw.lines(sup, escuro, False, [(x - 4, cy), (x - 1, cy + 3), (x + 4, cy - 3)], 2)
    elif status in (ERRO, CANCELADO):
        pygame.draw.line(sup, escuro, (x - 3, cy - 3), (x + 3, cy + 3), 2)
        pygame.draw.line(sup, escuro, (x + 3, cy - 3), (x - 3, cy + 3), 2)


def stepper(sup: pygame.Surface, q: tema.Quadro | None, rect: pygame.Rect, etapas: list[Etapa], t: float) -> None:
    """Stepper vertical: bola + nome + mensagem curta; linha ligando as etapas."""
    x = rect.x + RAIO_BOLA + tokens.E1
    for i, etapa in enumerate(etapas):
        cy = rect.y + i * ALTURA_LINHA + ALTURA_LINHA // 2
        if cy + ALTURA_LINHA // 2 > rect.bottom:
            break
        if i < len(etapas) - 1:
            cor_linha = tokens.COR["sucesso"] if etapa.status == OK else tokens.COR["borda"]
            pygame.draw.line(sup, cor_linha, (x, cy + RAIO_BOLA), (x, cy + ALTURA_LINHA - RAIO_BOLA), 2)
        _bola(sup, (x, cy), etapa.status, t)
        tx = x + RAIO_BOLA + tokens.E3
        largura = rect.right - tx
        cor_nome = "texto" if etapa.status != PENDENTE else "texto_suave"
        f = tema.fonte(tokens.T_CORPO)
        nome_rect = tema.texto(sup, q, etapa.nome, (tx, cy - f.get_height() // 2), cor=cor_nome,
                               tam=tokens.T_CORPO, negrito=etapa.status == RODANDO, largura_max=largura * 11 // 20)
        if etapa.mensagem:
            fl = tema.fonte(tokens.T_LEGENDA)
            tema.texto(sup, q, etapa.mensagem, (nome_rect.right + tokens.E3, cy - fl.get_height() // 2),
                       cor="texto_suave", tam=tokens.T_LEGENDA,
                       largura_max=rect.right - nome_rect.right - tokens.E3)
