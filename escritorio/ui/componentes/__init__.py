"""Componentes reutilizáveis da interface (um módulo por componente)."""

from __future__ import annotations

from .badge import badge, largura_badge
from .base import EstadoVisual, Interacao
from .botao import botao, largura_botao
from .campo import EstadoCampo, altura_campo, campo
from .cartao import cartao
from .dialogo import Dialogo, desenhar_dialogo
from .lista import EstadoLista, ItemLista, estado_vazio, lista
from .painel import painel
from .segmentado import interruptor, segmentado
from .stepper import Etapa, altura_stepper, stepper
from .texto_rolavel import EstadoRolagem, texto_rolavel
from .toast import GerenciadorToasts
from .tooltip import tooltip

__all__ = [
    "Dialogo",
    "Etapa",
    "EstadoCampo",
    "EstadoLista",
    "EstadoRolagem",
    "EstadoVisual",
    "GerenciadorToasts",
    "Interacao",
    "ItemLista",
    "altura_campo",
    "altura_stepper",
    "badge",
    "botao",
    "campo",
    "cartao",
    "desenhar_dialogo",
    "estado_vazio",
    "interruptor",
    "largura_badge",
    "largura_botao",
    "lista",
    "painel",
    "segmentado",
    "stepper",
    "texto_rolavel",
    "tooltip",
]
