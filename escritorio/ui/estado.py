"""Máquina de estados da aplicação (docs/arquitetura_ui.md).

INICIANDO → PRONTO ↔ OCUPADO; PRONTO/OCUPADO ↔ DIALOGO; qualquer → ENCERRANDO.
OCUPADO não trava a interface: só sinaliza que há trabalho em thread.
"""

from __future__ import annotations

from enum import Enum


class EstadoApp(Enum):
    INICIANDO = "iniciando"
    PRONTO = "pronto"
    OCUPADO = "ocupado"
    DIALOGO = "dialogo"
    ENCERRANDO = "encerrando"


TRANSICOES: dict[EstadoApp, frozenset[EstadoApp]] = {
    EstadoApp.INICIANDO: frozenset({EstadoApp.PRONTO, EstadoApp.ENCERRANDO}),
    EstadoApp.PRONTO: frozenset({EstadoApp.OCUPADO, EstadoApp.DIALOGO, EstadoApp.ENCERRANDO}),
    EstadoApp.OCUPADO: frozenset({EstadoApp.PRONTO, EstadoApp.DIALOGO, EstadoApp.ENCERRANDO}),
    EstadoApp.DIALOGO: frozenset({EstadoApp.PRONTO, EstadoApp.OCUPADO, EstadoApp.ENCERRANDO}),
    EstadoApp.ENCERRANDO: frozenset(),
}


class TransicaoInvalida(RuntimeError):
    pass


class MaquinaEstados:
    def __init__(self) -> None:
        self.atual = EstadoApp.INICIANDO

    def ir(self, destino: EstadoApp) -> None:
        if destino == self.atual:
            return
        if destino not in TRANSICOES[self.atual]:
            raise TransicaoInvalida(f"{self.atual.value} → {destino.value}")
        self.atual = destino

    def sincronizar(self, *, dialogo: bool, ocupado: bool) -> EstadoApp:
        """Deriva o estado a partir dos fatos (diálogo aberto, trabalho rodando)."""
        if self.atual in (EstadoApp.INICIANDO, EstadoApp.ENCERRANDO):
            return self.atual
        if dialogo:
            self.ir(EstadoApp.DIALOGO)
        elif ocupado:
            self.ir(EstadoApp.OCUPADO)
        else:
            self.ir(EstadoApp.PRONTO)
        return self.atual
