"""Publicação do agente Social Media (PASSO 5).

Uma rede = um conector. O serviço aplica as travas (linter, dry_run, limites,
kill switch, idempotência, divulgação de afiliado) e grava o log local sem
segredos.

Nada aqui importa rede: o transporte HTTP fica dentro do conector, e o
conector do Instagram desta etapa é esqueleto.
"""

from __future__ import annotations

from .config import (
    MODO_AGENDADO,
    MODO_AUTOMATICO,
    MODO_MANUAL,
    ConfigPublicacao,
    ContaPublicacao,
    ErroConfigPublicacao,
    carregar_config_publicacao,
)
from .conectores import (
    REDE_INSTAGRAM,
    ConectorFalso,
    ConectorInstagram,
    ConectorRede,
    ResultadoPublicacao,
    ResultadoValidacao,
)
from .log import LogPublicacao, RegistroPublicacao, redigir_segredos
from .servico import (
    ESTADO_AGENDADO,
    ESTADO_BLOQUEADO,
    ESTADO_ENVIADO,
    ESTADO_FALHOU,
    ESTADO_PENDENTE,
    ErroPublicacao,
    ServicoPublicacao,
    StatusPublicacao,
)

__all__ = [
    "MODO_AGENDADO",
    "MODO_AUTOMATICO",
    "MODO_MANUAL",
    "ConfigPublicacao",
    "ContaPublicacao",
    "ConectorFalso",
    "ConectorInstagram",
    "ConectorRede",
    "ESTADO_AGENDADO",
    "ESTADO_BLOQUEADO",
    "ESTADO_ENVIADO",
    "ESTADO_FALHOU",
    "ESTADO_PENDENTE",
    "ErroConfigPublicacao",
    "ErroPublicacao",
    "LogPublicacao",
    "REDE_INSTAGRAM",
    "RegistroPublicacao",
    "ResultadoPublicacao",
    "ResultadoValidacao",
    "ServicoPublicacao",
    "StatusPublicacao",
    "carregar_config_publicacao",
    "redigir_segredos",
]
