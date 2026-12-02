"""Área de transferência: SDL primeiro; no Windows, os comandos do sistema como reserva.

Nada sai da máquina: ``clip`` e ``Get-Clipboard`` são locais. Falha vira
``False``/``""`` — quem chama mostra o aviso, nunca uma exceção.
"""

from __future__ import annotations

import logging
import subprocess
import sys

import pygame

logger = logging.getLogger(__name__)

TIMEOUT_S = 5
COMANDO_COLAR = ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-Clipboard -Raw"]


def copiar(texto: str) -> bool:
    try:
        pygame.scrap.put_text(texto)
        if pygame.scrap.get_text() == texto:
            return True
    except pygame.error as exc:
        logger.debug("Clipboard do SDL indisponível: %s", exc)
    if sys.platform != "win32":
        return False
    try:
        subprocess.run(["clip"], input=texto.encode("utf-16-le"), check=True, timeout=TIMEOUT_S)
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Não consegui copiar: %s", exc)
        return False


def colar() -> str:
    try:
        texto = pygame.scrap.get_text()
        if texto:
            return texto
    except pygame.error as exc:
        logger.debug("Clipboard do SDL indisponível: %s", exc)
    if sys.platform != "win32":
        return ""
    try:
        saida = subprocess.run(COMANDO_COLAR, capture_output=True, check=True, timeout=TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("Não consegui colar: %s", exc)
        return ""
    return saida.stdout.decode("utf-8", errors="replace").strip()
