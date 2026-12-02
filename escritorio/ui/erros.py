"""Tratamento central de erros da interface.

Toda ação disparada pela interface passa por :meth:`CentralErros.protegido`:
uma exceção vira registro em ``dados/app.log`` (com traceback) e um aviso na
tela com "Ver detalhes". O app nunca fecha por causa de um botão.
Segredos são redigidos antes de ir para o log ou para a tela.
"""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from ..ia.privacidade_texto import sanitizar_texto

T = TypeVar("T")

NOME_LOG = "escritorio.app_log"
FORMATO_LOG = "%(asctime)s %(levelname)s %(message)s"


@dataclass(slots=True, frozen=True)
class Aviso:
    titulo: str
    mensagem: str
    detalhes: str = ""
    tom: str = "perigo"


class CentralErros:
    def __init__(self, caminho_log: Path, notificar: Callable[[Aviso], None]) -> None:
        self.caminho_log = Path(caminho_log)
        self._notificar = notificar
        self.caminho_log.parent.mkdir(parents=True, exist_ok=True)
        self._logger = logging.getLogger(f"{NOME_LOG}.{id(self)}")
        self._logger.propagate = False
        self._logger.setLevel(logging.INFO)
        self._handler = logging.FileHandler(self.caminho_log, encoding="utf-8")
        self._handler.setFormatter(logging.Formatter(FORMATO_LOG))
        self._logger.addHandler(self._handler)

    def registrar(self, contexto: str, exc: BaseException) -> Aviso:
        detalhes = sanitizar_texto("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
        mensagem = sanitizar_texto(str(exc)) or type(exc).__name__
        self._logger.error("Falha em %s: %s\n%s", contexto, mensagem, detalhes)
        aviso = Aviso(titulo=f"Falha em {contexto}", mensagem=mensagem, detalhes=detalhes)
        self._notificar(aviso)
        return aviso

    def registrar_texto(self, contexto: str, mensagem: str, detalhes: str = "") -> Aviso:
        """Erro que já chegou como dado (ex.: evento de erro de um trabalho)."""
        mensagem, detalhes = sanitizar_texto(mensagem), sanitizar_texto(detalhes)
        self._logger.error("Falha em %s: %s\n%s", contexto, mensagem, detalhes)
        aviso = Aviso(titulo=f"Falha em {contexto}", mensagem=mensagem, detalhes=detalhes)
        self._notificar(aviso)
        return aviso

    def info(self, mensagem: str) -> None:
        self._logger.info(sanitizar_texto(mensagem))

    def protegido(self, contexto: str, funcao: Callable[..., T], *args: Any, **kwargs: Any) -> T | None:
        try:
            return funcao(*args, **kwargs)
        except Exception as exc:
            self.registrar(contexto, exc)
            return None

    def fechar(self) -> None:
        self._logger.removeHandler(self._handler)
        self._handler.close()
