"""Preferências da interface persistidas em arquivo local (JSON).

Tela atual, modo Natal, tamanho da janela, chat aberto e zoom do escritório.
Arquivo corrompido ou com valor fora da faixa cai no padrão, sem erro visível.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator

logger = logging.getLogger(__name__)

TELAS = ("escritorio", "ofertas", "relatorios", "agentes", "radar", "configuracoes")
MODOS_NATAL = ("auto", "ligado", "desligado")
LARGURA_MIN, ALTURA_MIN = 1280, 720
LARGURA_PADRAO, ALTURA_PADRAO = 1600, 900
ZOOM_MIN, ZOOM_MAX = 0.6, 2.0
NOME_ARQUIVO = "ui_prefs.json"


class Prefs(BaseModel):
    model_config = ConfigDict(extra="ignore", validate_assignment=False)

    tela: str = "escritorio"
    modo_natal: str = "ligado"
    largura: int = LARGURA_PADRAO
    altura: int = ALTURA_PADRAO
    tela_cheia: bool = False
    chat_aberto: bool = False
    zoom: float = 1.0

    @field_validator("tela", mode="before")
    @classmethod
    def _tela(cls, valor: object) -> str:
        return valor if valor in TELAS else "escritorio"  # type: ignore[return-value]

    @field_validator("modo_natal", mode="before")
    @classmethod
    def _natal(cls, valor: object) -> str:
        return valor if valor in MODOS_NATAL else "ligado"  # type: ignore[return-value]

    @field_validator("largura", mode="before")
    @classmethod
    def _largura(cls, valor: object) -> int:
        return max(LARGURA_MIN, int(valor)) if isinstance(valor, int | float) else LARGURA_PADRAO

    @field_validator("altura", mode="before")
    @classmethod
    def _altura(cls, valor: object) -> int:
        return max(ALTURA_MIN, int(valor)) if isinstance(valor, int | float) else ALTURA_PADRAO

    @field_validator("zoom", mode="before")
    @classmethod
    def _zoom(cls, valor: object) -> float:
        return max(ZOOM_MIN, min(ZOOM_MAX, float(valor))) if isinstance(valor, int | float) else 1.0


def carregar(caminho: Path) -> Prefs:
    try:
        bruto = json.loads(Path(caminho).read_text(encoding="utf-8"))
        if not isinstance(bruto, dict):
            return Prefs()
        return Prefs.model_validate(bruto)
    except FileNotFoundError:
        return Prefs()
    except (OSError, ValueError) as exc:
        logger.warning("Preferências da interface ilegíveis (%s); usando o padrão.", exc)
        return Prefs()


def salvar(prefs: Prefs, caminho: Path) -> None:
    caminho = Path(caminho)
    caminho.parent.mkdir(parents=True, exist_ok=True)
    temporario = caminho.with_suffix(".tmp")
    temporario.write_text(json.dumps(prefs.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
    temporario.replace(caminho)
