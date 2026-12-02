"""Ponto de entrada do ESCRITÓRIO DE OFERTAS.

Uso local:
    python -m escritorio.app              # interface nova
    python -m escritorio.app --classico   # interface antiga (OfficeApp)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

NOME_PREFS = "ui_prefs.json"
NOME_LOG_APP = "app.log"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ESCRITÓRIO DE OFERTAS", add_help=False)
    parser.add_argument("--classico", action="store_true", help="Abre a interface antiga")
    args, resto = parser.parse_known_args(argv)
    if args.classico or resto:
        from .ui.app import main as main_classico

        return main_classico(resto)

    from .config.logging_config import configure_logging
    from .config.settings import get_settings
    from .servicos.container import criar_servicos
    from .ui.aplicacao import Aplicacao

    configure_logging(Path("dados") / "logs" / "escritorio.log", "INFO")
    settings = get_settings()
    configure_logging(settings.log_path, settings.log_level)
    app = Aplicacao(criar_servicos(settings), caminho_prefs=settings.data_dir / NOME_PREFS,
                    caminho_log=settings.data_dir / NOME_LOG_APP)
    return app.executar()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
