"""Ponto de entrada do ESCRITÓRIO DE OFERTAS.

Uso local:
    python -m escritorio.app
"""

from __future__ import annotations

import sys

from .ui.app import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
