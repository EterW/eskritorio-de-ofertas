"""Guarda de número: o LLM local não pode inventar valor no relatório.

A regra da especificação (docs/agente_nsi_ofertas.md, regra 4) é dura: todo
número do relatório sai com a etiqueta de origem e nada é inventado. O LLM
local (qwen3:4b-instruct) é bom em texto e ruim em contenção numérica: ele
escreve "CPA abaixo de R$ 20,00" e "CTR acima de 3%" quando o contexto só
tinha o CPA alvo.

Este módulo é a rede de segurança:

1. o contexto que foi dado ao LLM é varrido e os números dele viram a
   **lista branca**;
2. todo número que sai do LLM e não está na lista branca vira
   ``indisponível`` — a frase continua útil e deixa de fingir precisão.

O determinístico nunca passa por aqui: os números dele já nascem com a
etiqueta de origem certa (``Metrica``/``TextoOrigem``).
"""

from __future__ import annotations

import re
from typing import Any
# Formas numéricas que o LLM usa: dinheiro, porcentagem, multiplicador,
# inteiro com dois ou mais dígitos e faixa numérica ("25-40 anos").
# A ordem importa: dinheiro primeiro (para "R$ 18,16" sair inteiro), depois a
# faixa, depois a porcentagem, depois o multiplicador, por último o inteiro.
# O sufixo (+, k, mil, m) entra na captura para não deixar lixo ao lado.
RE_NUMERO = re.compile(
    r"R\$\s*\d+(?:[.,]\d+)*"
    r"|\b\d+\s*[-–]\s*\d+\s*(?=\s*(?:anos|meses|dias|%|x|vezes))"
    r"|\b\d+(?:[.,]\d+)?\s*%"
    r"|\b\d+(?:[.,]\d+)?\s*(?:x|vezes)\b"
    r"|\b\d{2,}\b(?:\s*(?:k|m|mil|milhão|milhões))?\+?",
    re.IGNORECASE,
)

# Números de contagem que são estrutura, não métrica: "3 criativos", "7 dias".
# Eles não são invenção — são o shape do plano. O LLM pode escrever "3
# criativos" (o config pede 3), mas não "12 visitas" nem "CTR de 3%".
PERMITIDOS_EstrutURA = {
    "1", "2", "3", "4", "5", "6", "7", "8", "9", "10",
}

# Todo número que não estiver na lista branca vira isto.
TEXTO_INDISPONIVEL = "indisponível"


def numeros_do_contexto(*valores: Any) -> set[str]:
    """Os números que estão no contexto, em duas formas normalizadas.

    A comparação aceita "29,82" e "29.82" como o mesmo valor, para que o
    LLM escrever o número no formato brasileiro não caia na guarda.
    """

    achados: set[str] = set()
    for valor in valores:
        if valor is None:
            continue
        for bruto in re.findall(r"\d+(?:[.,]\d+)*", str(valor)):
            achados.add(bruto)
            achados.add(bruto.replace(".", "").replace(",", "."))
            achados.add(bruto.replace(",", "").replace(".", ","))
    return achados


def sem_numeros_inventados(texto: str, permitidos: set[str]) -> str:
    """Troca por ``indisponível`` todo número fora da lista branca.

    A troca é semântica, não só textual: "abaixo de R$ 20,00" vira "abaixo de
    indisponível" e "público de 25-40 anos" vira "público de indisponível
    anos". O sentido da frase sobrevive — o que não sobrevive é a falsa
    precisão.

    Porcentagem e multiplicador (``3%``, ``3x``) são sempre inventados: eles
    são métrica de campanha, e a métrica de campanha só existe no painel do
    dono. A lista branca só valida dinheiro e contagem de estrutura.
    """

    def trocar(match: re.Match[str]) -> str:
        bruto = match.group(0)
        digitos = re.findall(r"\d+(?:[.,]\d+)*", bruto)
        if not digitos:
            return bruto
        # Porcentagem e multiplicador nunca passam: são número de campanha.
        if re.search(r"[%]|x\b|vezes", bruto, re.IGNORECASE):
            return TEXTO_INDISPONIVEL
        for digito in digitos:
            normalizado = digito.replace(".", "").replace(",", ".")
            if digito in permitidos or normalizado in permitidos:
                return bruto
        # Contagem pequena é estrutura do plano (3 criativos, 7 dias).
        if len(digitos) == 1 and digitos[0] in PERMITIDOS_EstrutURA:
            return bruto
        # "R$ 20,00" -> "indisponível"; "25-40" -> "indisponível".
        return TEXTO_INDISPONIVEL

    limpo = RE_NUMERO.sub(trocar, texto or "")
    # O sufixo da unidade fica solto quando o número virou "indisponível":
    # "indisponível BRL" -> "indisponível". A unidade em si não é o problema;
    # o valor que era.
    limpo = re.sub(
        rf"{TEXTO_INDISPONIVEL}\s+(?:BRL|R\$|%|x|vezes|visitas?|conversões?)",
        TEXTO_INDISPONIVEL,
        limpo,
        flags=re.IGNORECASE,
    )
    # A faixa numérica consumiu o espaço antes da unidade: "indisponívelanos".
    limpo = re.sub(
        rf"{TEXTO_INDISPONIVEL}(?=(?:anos|meses|dias|%))",
        f"{TEXTO_INDISPONIVEL} ",
        limpo,
        flags=re.IGNORECASE,
    )
    # "acima de indisponível" / "crescimento de indisponível" não leem como
    # frase. A métrica não existe ainda: o limite é a própria ausência de
    # número. A forma neutra é "acima de [indisponível]" — o colchete marca
    # que ali caberia um número.
    limpo = re.sub(
        r"\b(acima|abaixo|sobre|mais de|menos de|mínimo|máximo|superior|inferior)"
        r"(\s+(?:de|do|da|em|para|com))?\s+"
        rf"{TEXTO_INDISPONIVEL}\b",
        r"\1\2 [indisponível]",
        limpo,
        flags=re.IGNORECASE,
    )
    # "conversão > indisponível" e "CPA < indisponível": comparação com
    # número que não existe.
    limpo = re.sub(
        rf"(>=|<=|>|<)\s*{TEXTO_INDISPONIVEL}\b",
        r"\1 [indisponível]",
        limpo,
        flags=re.IGNORECASE,
    )
    # "o CPA ultrapassar indisponível" — verbo, não comparativo. Sem o
    # colchete, "ultrapassar indisponível" não se lê.
    limpo = re.sub(
        rf"\b(ultrapassar|exceder|bater|atingir)\s+{TEXTO_INDISPONIVEL}\b",
        r"\1 [indisponível]",
        limpo,
        flags=re.IGNORECASE,
    )
    return limpo


def lista_sem_numeros(bruto: Any, permitidos: set[str]) -> list[str]:
    """Aplica :func:`sem_numeros_inventados` em cada item de uma lista."""

    if not isinstance(bruto, list):
        return []
    return [
        sem_numeros_inventados(str(item).strip(), permitidos)
        for item in bruto
        if str(item).strip()
    ]


__all__ = [
    "RE_NUMERO",
    "TEXTO_INDISPONIVEL",
    "lista_sem_numeros",
    "numeros_do_contexto",
    "sem_numeros_inventados",
]
