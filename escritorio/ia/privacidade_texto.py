"""Sanitização de texto antes de sair do processo.

Uma função só, usada por dois lados: o prompt do LLM (PASSO 4) e o log de
publicação (PASSO 5). O objetivo é simples: nenhum texto que vá para o
modelo ou para o arquivo de log carrega credencial junto.

O que é redigido:

- parâmetro de URL: ``token=...``, ``sig=...``, ``access_token=...``
- atribuição: ``access_token: ...``, ``senha=...``, ``secret=...``
- token solto com cara de credencial: ``EAAB...``, ``sk-...``, ``Bearer ...``

O que **não** é redigido: o resto da URL, o texto do post, o caminho de
arquivo. O que muda é só o valor da credencial.
"""

from __future__ import annotations

import re

from .provedores.privacidade import CNPJ_REGEX, CPF_REGEX, EMAIL_REGEX, TELEFONE_BR_REGEX

REDACAO = "[redigido]"

_PADRAO_QUERY_SEGREDO = re.compile(
    r"(?i)\b(access_token|token|api_key|apikey|secret|client_secret|sig|signature|password|senha)"
    r"=(?P<valor>[^&\s\"'#]+)"
)

_PADRAO_ATRIBUICAO_SEGREDO = re.compile(
    r"(?i)\b(access_token|api_key|apikey|client_secret|bot_token|senha|password|secret|token)"
    r"\s*[:=]\s*(?P<valor>[^\s\"',;]+)"
)

_PADROES_TOKEN_SOLTO = (
    re.compile(r"(?i)\b(?:EAAB|EAA|EAAC)[A-Za-z0-9_\-]{20,}"),
    re.compile(r"(?i)\b(?:sk|pk|ghp|gho|xox[baprs])[-_][A-Za-z0-9\-]{16,}"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{16,}"),
    re.compile(r"(?i)\b[A-Fa-f0-9]{32,}\b"),
)


def sanitizar_texto(texto: str) -> str:
    """Troca o valor de qualquer credencial por ``[redigido]``.

    A URL, o link e o texto continuam — só a credencial sai.
    """
    if not texto:
        return ""
    resultado = _PADRAO_QUERY_SEGREDO.sub(
        lambda match: f"{match.group(1)}={REDACAO}", texto
    )
    resultado = _PADRAO_ATRIBUICAO_SEGREDO.sub(
        lambda match: f"{match.group(1)}={REDACAO}", resultado
    )
    for padrao in _PADROES_TOKEN_SOLTO:
        resultado = padrao.sub(REDACAO, resultado)
    return resultado


# ===== Dados pessoais (Radar de Reclamações, LGPD) =====
# Reaproveita os padrões do roteador de IA e acrescenta CEP. Nome e cidade de
# consumidor nunca chegam aqui: o coletor nem lê esses campos.

_PADRAO_CEP = re.compile(r"\b\d{5}-?\d{3}\b")


def remover_dados_pessoais(texto: str) -> str:
    """Credenciais + e-mail, telefone, CPF, CNPJ e CEP trocados por ``[redigido]``."""
    resultado = sanitizar_texto(texto)
    for padrao in (EMAIL_REGEX, CNPJ_REGEX, CPF_REGEX, TELEFONE_BR_REGEX, _PADRAO_CEP):
        resultado = padrao.sub(REDACAO, resultado)
    return resultado
