"""Módulo de importação e análise de métricas."""
from __future__ import annotations

from .importador import parse_meta_ads_csv, parse_generic_csv, parse_xlsx
from .analista import diagnosticar_anuncio, gerar_resumo_analista

__all__ = [
    "parse_meta_ads_csv",
    "parse_generic_csv",
    "parse_xlsx",
    "diagnosticar_anuncio",
    "gerar_resumo_analista",
]
