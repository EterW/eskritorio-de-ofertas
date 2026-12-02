"""Tela Agentes: grade com o estado de cada agente e Pausar/Retomar."""

from __future__ import annotations

from typing import Any

import pygame

from .. import layout, tema, tokens
from ..componentes import badge, botao, cartao, estado_vazio
from ..scene import STATUS_TEXTO
from .base import Contexto, TelaBase, cabecalho
from .escritorio import TOM_STATUS

CELULA_W, CELULA_H = 260, 132
PASSO_ROLAGEM = 60


class TelaAgentes(TelaBase):
    ident = "agentes"
    titulo = "Agentes"
    icone = "agentes"

    def __init__(self) -> None:
        self.rolagem = 0
        self._altura = 0
        self._visivel = 0

    def desenhar(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        agentes = ctx.servicos.agentes.agentes()
        trabalhando = ctx.servicos.agentes.trabalhando()
        y = cabecalho(sup, q, area, "Agentes", f"{len(agentes)} agentes · {trabalhando} trabalhando agora")
        grade_area = pygame.Rect(area.x, y, area.width, area.bottom - y)
        if not agentes:
            estado_vazio(sup, q, grade_area, "Nenhum agente carregado", "O orquestrador ainda não respondeu.")
            return
        celulas = layout.grade(grade_area, len(agentes), largura_min=CELULA_W, altura=CELULA_H, espaco=tokens.E3)
        self._altura = celulas[-1].bottom - grade_area.y
        self._visivel = grade_area.height
        self.rolagem = max(0, min(self.rolagem, max(0, self._altura - self._visivel)))
        q.rolavel(grade_area, "agentes:grade")
        anterior = sup.get_clip()
        sup.set_clip(grade_area)
        for agente, celula in zip(agentes, celulas, strict=True):
            r = celula.move(0, -self.rolagem)
            if r.bottom >= grade_area.y and r.y <= grade_area.bottom:
                self._celula(sup, q if grade_area.contains(r) else None, ctx, r, agente)
        sup.set_clip(anterior)

    def _celula(self, sup: pygame.Surface, q: tema.Quadro | None, ctx: Contexto, rect: pygame.Rect,
                agente: dict[str, Any]) -> None:
        status = str(agente.get("status", "PARADO"))
        pausado = bool(agente.get("paused"))
        tom = "neutro" if pausado else TOM_STATUS.get(status, "neutro")
        interno = cartao(sup, q, rect, str(agente.get("name", agente.get("id"))),
                         faixa=tokens.COR["texto_suave"] if pausado else None)
        tema.texto(sup, q, str(agente.get("role", "")), (interno.x, interno.y - tokens.E1), cor="texto_suave",
                   tam=tokens.T_LEGENDA, largura_max=interno.width)
        badge(sup, q, (interno.x, interno.y + tokens.E4), "pausado" if pausado else STATUS_TEXTO.get(status, status.lower()),
              tom)
        tarefa = str(agente.get("current_task") or "")
        if tarefa:
            tema.texto(sup, q, tarefa, (interno.x, interno.y + 44), cor="texto_suave", tam=tokens.T_LEGENDA,
                       largura_max=interno.width)
        lado = tokens.ALTURA_BOTAO
        rotulo = "Retomar" if pausado else "Pausar"
        botao(sup, q, ctx.ui, pygame.Rect(interno.right - lado, rect.y + tokens.E3, lado, lado),
              f"{rotulo} {agente.get('name', '')}", "agentes:pausar", agente.get("id"), variante="icone",
              icone_nome="play" if pausado else "pausa", tooltip=rotulo)

    def acao(self, ctx: Contexto, nome: str, dado: Any) -> bool:
        if nome == "pausar":
            ctx.servicos.agentes.pausar_retomar(str(dado))
            return True
        return False

    def rolar(self, ctx: Contexto, ident: str, passos: int) -> bool:
        if ident != "agentes:grade":
            return False
        self.rolagem = max(0, min(max(0, self._altura - self._visivel), self.rolagem - passos * PASSO_ROLAGEM))
        return True
