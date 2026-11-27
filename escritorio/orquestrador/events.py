"""Eventos trocados entre o orquestrador e a interface."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class OfficeEvent:
    type: str
    data: dict[str, Any] = field(default_factory=dict)
