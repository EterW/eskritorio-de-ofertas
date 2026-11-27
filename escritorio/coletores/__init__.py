"""Pacote de coletores reais de inteligência de mercado."""
from __future__ import annotations

from .base import CollectorBase, CollectorResult, CollectorFormatError
from .meta_ads import MetaAdsCollector
from .tiktok_cc import TikTokCreativeCenterCollector
from .hotmart import HotmartCollector
from .google_trends import GoogleTrendsCollector, ExplodingTopicsCollector

__all__ = [
    "CollectorBase",
    "CollectorResult",
    "CollectorFormatError",
    "MetaAdsCollector",
    "TikTokCreativeCenterCollector",
    "HotmartCollector",
    "GoogleTrendsCollector",
    "ExplodingTopicsCollector",
]
