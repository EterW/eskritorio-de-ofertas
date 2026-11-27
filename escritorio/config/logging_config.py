"""Log rotativo sem telemetria."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path


_ESCRITORIO_HANDLER_ATTR = "_escritorio_handler"

# Segredos que podem aparecer em URLs/mensagens de erro: nunca vão para o log.
_SEGREDOS = (
    (re.compile(r"((?:access_token|client_secret|client_id)=)[^&\s'\"]+", re.I), r"\1***"),
    (re.compile(r"(Basic\s+)[A-Za-z0-9+/=]{8,}", re.I), r"\1***"),
    (re.compile(r"(api\.telegram\.org/bot)[^/\s'\"]+", re.I), r"\1***"),
    (re.compile(r"(discord(?:app)?\.com/api/webhooks/\d+/)[^\s'\"/?]+", re.I), r"\1***"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{8,}", re.I), r"\1***"),
    (re.compile(r"\bEAA[A-Za-z0-9]{20,}\b"), "***"),  # token da Meta solto
)


def mascarar_segredos(texto: str) -> str:
    for padrao, troca in _SEGREDOS:
        texto = padrao.sub(troca, texto)
    return texto


class FormatterSemSegredos(logging.Formatter):
    """Formata normalmente e depois apaga tokens (inclusive dentro de tracebacks)."""

    def format(self, record: logging.LogRecord) -> str:
        return mascarar_segredos(super().format(record))


def configure_logging(log_path: Path, level: str = "INFO") -> None:
    """Configura um log local com no máximo cinco arquivos de 2 MB.
    Substitui o handler anterior do escritório se já existir.
    """

    log_path.parent.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(getattr(logging, level.upper(), logging.INFO))

    formatter = FormatterSemSegredos(
        "%(asctime)s | %(levelname)s | %(threadName)s | %(name)s | %(message)s"
    )
    # httpx/httpcore registram a URL inteira em INFO (com token na query/caminho).
    for barulhento in ("httpx", "httpcore"):
        logging.getLogger(barulhento).setLevel(logging.WARNING)

    # Remove handler anterior do escritório se existir
    for handler in list(root.handlers):
        if getattr(handler, _ESCRITORIO_HANDLER_ATTR, False):
            root.removeHandler(handler)
            handler.close()

    file_handler = RotatingFileHandler(
        log_path, maxBytes=2 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler._escritorio_handler = True  # type: ignore[attr-defined]
    root.addHandler(file_handler)

    # Console handler se não houver
    # Só o console "puro" (não mexe em handlers de terceiros, ex.: os do pytest).
    consoles = [h for h in root.handlers if type(h) is logging.StreamHandler]
    if not consoles:
        console = logging.StreamHandler()
        root.addHandler(console)
        consoles = [console]
    for console in consoles:
        console.setFormatter(formatter)
