"""Contrato das telas e o contexto que a aplicação entrega a elas.

Cada tela desenha a área central (e, se quiser, o painel direito) a partir do
estado dos serviços, e trata as próprias ações (``"<tela>:<acao>"``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import pygame

from .. import tema, tokens
from ..componentes import Dialogo, EstadoCampo, GerenciadorToasts, Interacao
from ..prefs import Prefs


@dataclass(slots=True)
class Contexto:
    """O que as telas enxergam da aplicação (serviços e utilidades de UI)."""

    ui: Interacao
    toasts: GerenciadorToasts
    prefs: Prefs
    servicos: Any  # Servicos (escritorio/ui/aplicacao.py)
    t: float = 0.0
    natal: bool = False  # modo Natal ativo neste quadro (o app atualiza a cada quadro)
    abrir_dialogo: Callable[[Dialogo], None] = field(default=lambda d: None)
    ir_para: Callable[[str], None] = field(default=lambda tela: None)
    copiar: Callable[[str], bool] = field(default=lambda texto: False)
    colar: Callable[[], str] = field(default=lambda: "")
    focar: Callable[[str | None], None] = field(default=lambda ident: None)

    def avisar(self, mensagem: str, tom: str = "info", detalhes: str = "") -> None:
        self.toasts.adicionar(mensagem, tom, detalhes)


class Tela(Protocol):
    ident: str
    titulo: str
    icone: str

    def desenhar(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None: ...

    def tem_painel_direito(self, ctx: Contexto) -> bool: ...

    def desenhar_direito(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None: ...

    def acao(self, ctx: Contexto, nome: str, dado: Any) -> bool: ...

    def tecla(self, ctx: Contexto, evento: pygame.event.Event) -> bool: ...

    def rolar(self, ctx: Contexto, ident: str, passos: int) -> bool: ...

    def atualizar(self, ctx: Contexto, dt: float) -> None: ...

    def mouse(self, ctx: Contexto, evento: pygame.event.Event, area: pygame.Rect) -> bool: ...

    def campos(self) -> dict[str, EstadoCampo]: ...


class TelaBase:
    """Implementação padrão (sem painel direito, sem teclas próprias)."""

    ident = ""
    titulo = ""
    icone = ""

    def desenhar(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        raise NotImplementedError

    def tem_painel_direito(self, ctx: Contexto) -> bool:
        return False

    def desenhar_direito(self, sup: pygame.Surface, q: tema.Quadro, ctx: Contexto, area: pygame.Rect) -> None:
        return None

    def acao(self, ctx: Contexto, nome: str, dado: Any) -> bool:
        return False

    def tecla(self, ctx: Contexto, evento: pygame.event.Event) -> bool:
        return False

    def rolar(self, ctx: Contexto, ident: str, passos: int) -> bool:
        return False

    def atualizar(self, ctx: Contexto, dt: float) -> None:
        return None

    def mouse(self, ctx: Contexto, evento: pygame.event.Event, area: pygame.Rect) -> bool:
        """Eventos de mouse que não caíram em nenhum controle (ex.: arrastar o canvas)."""
        return False

    def campos(self) -> dict[str, EstadoCampo]:
        """Campos de texto da tela, por id (o app dá foco e entrega o teclado)."""
        return {}


def cabecalho(sup: pygame.Surface, q: tema.Quadro, area: pygame.Rect, titulo: str, subtitulo: str = "") -> int:
    """Título grande da tela; devolve o y logo abaixo."""
    tema.texto(sup, q, titulo, (area.x, area.y), tam=tokens.T_TITULO, negrito=True, largura_max=area.width)
    y = area.y + tokens.T_TITULO + tokens.E3
    if subtitulo:
        tema.texto(sup, q, subtitulo, (area.x, y), cor="texto_suave", largura_max=area.width)
        y += tokens.T_CORPO + tokens.E4
    return y
