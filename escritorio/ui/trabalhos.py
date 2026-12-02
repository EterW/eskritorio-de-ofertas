"""Executor de trabalho longo em thread, com fila de eventos e cancelamento.

A interface nunca espera: ela submete um trabalho (função que recebe um
``ControleTrabalho``), segue desenhando e, a cada frame, drena os eventos com
:meth:`Executor.drenar`. Cancelar seta um ``threading.Event`` que a função
consulta; o fim do trabalho sempre vira exatamente um evento final.
"""

from __future__ import annotations

import logging
import queue
import threading
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ..ia.privacidade_texto import sanitizar_texto

logger = logging.getLogger(__name__)

PROGRESSO = "progresso"
CONCLUIDO = "concluido"
ERRO = "erro"
CANCELADO = "cancelado"
TIPOS_FINAIS = frozenset({CONCLUIDO, ERRO, CANCELADO})

ESPERA_ENCERRAR_S = 3.0


@dataclass(slots=True, frozen=True)
class EventoTrabalho:
    trabalho: str
    tipo: str
    dados: Any = None
    mensagem: str = ""
    detalhe: str = ""

    @property
    def final(self) -> bool:
        return self.tipo in TIPOS_FINAIS


class ControleTrabalho:
    """O que a função de trabalho enxerga: cancelamento e emissão de progresso."""

    def __init__(self, nome: str, fila: queue.Queue[EventoTrabalho]) -> None:
        self.nome = nome
        self._fila = fila
        self.evento_cancelar = threading.Event()

    @property
    def cancelado(self) -> bool:
        return self.evento_cancelar.is_set()

    def emitir(self, dados: Any, mensagem: str = "") -> None:
        self._fila.put(EventoTrabalho(self.nome, PROGRESSO, dados, mensagem))


Tarefa = Callable[[ControleTrabalho], Any]


class Executor:
    """Uma thread por trabalho nomeado; nunca dois trabalhos com o mesmo nome."""

    def __init__(self) -> None:
        self._fila: queue.Queue[EventoTrabalho] = queue.Queue()
        self._threads: dict[str, threading.Thread] = {}
        self._controles: dict[str, ControleTrabalho] = {}
        self._trava = threading.Lock()

    def rodando(self, nome: str) -> bool:
        with self._trava:
            thread = self._threads.get(nome)
            return thread is not None and thread.is_alive()

    def algum_rodando(self) -> bool:
        with self._trava:
            return any(t.is_alive() for t in self._threads.values())

    def rodando_agora(self) -> list[str]:
        with self._trava:
            return [nome for nome, t in self._threads.items() if t.is_alive()]

    def submeter(self, nome: str, tarefa: Tarefa) -> bool:
        """Inicia ``tarefa`` numa thread. Devolve False se já há um trabalho com esse nome."""
        if self.rodando(nome):
            return False
        controle = ControleTrabalho(nome, self._fila)
        thread = threading.Thread(target=self._rodar, args=(controle, tarefa), name=f"trabalho-{nome}", daemon=True)
        with self._trava:
            self._threads[nome] = thread
            self._controles[nome] = controle
        thread.start()
        return True

    def _rodar(self, controle: ControleTrabalho, tarefa: Tarefa) -> None:
        nome = controle.nome
        try:
            resultado = tarefa(controle)
        except Exception as exc:  # a thread nunca morre com exceção solta
            detalhe = sanitizar_texto(traceback.format_exc())
            logger.error("Trabalho %s falhou:\n%s", nome, detalhe)
            self._fila.put(EventoTrabalho(nome, ERRO, None, sanitizar_texto(str(exc)) or type(exc).__name__, detalhe))
            return
        if controle.cancelado:
            self._fila.put(EventoTrabalho(nome, CANCELADO, resultado, "Cancelado."))
        else:
            self._fila.put(EventoTrabalho(nome, CONCLUIDO, resultado))

    def cancelar(self, nome: str) -> None:
        with self._trava:
            controle = self._controles.get(nome)
        if controle is not None:
            controle.evento_cancelar.set()

    def drenar(self) -> list[EventoTrabalho]:
        eventos: list[EventoTrabalho] = []
        while True:
            try:
                eventos.append(self._fila.get_nowait())
            except queue.Empty:
                return eventos

    def encerrar(self, timeout: float = ESPERA_ENCERRAR_S) -> bool:
        """Cancela tudo e espera as threads. Devolve True se todas terminaram."""
        with self._trava:
            controles = list(self._controles.values())
            threads = list(self._threads.values())
        for controle in controles:
            controle.evento_cancelar.set()
        por_thread = timeout / max(1, len(threads))
        for thread in threads:
            thread.join(por_thread)
        vivas = [t.name for t in threads if t.is_alive()]
        if vivas:
            logger.warning("Threads ainda vivas ao encerrar: %s", ", ".join(vivas))
        return not vivas
