"""Contratos validados das respostas de IA."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class DirectorReply(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    resposta: str = Field(min_length=1, max_length=8000)
    acao: str = Field(default="RESPOSTA", max_length=120)
    fase: int = Field(default=1, ge=1, le=6)
