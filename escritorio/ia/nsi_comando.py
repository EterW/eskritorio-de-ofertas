"""Parser do comando ``NSI <url> [observações]`` e dos níveis de análise.

Função pura: transforma texto em dados. Não toca em rede, banco nem disco.

A URL pode vir colada em qualquer texto (``"analisa isso: https://x.com/a"``),
então o parser procura a primeira URL http/https válida. Quando não há URL,
devolve o motivo como texto — o chamador mostra a mensagem de uso.

Níveis (docs/agente_nsi_ofertas.md):

- ``1`` — ficha rápida: coleta, stack e funil visível.
- ``2`` — nível 1 + estimativas e orçamento.
- ``3`` — nível 2 + Revisor de Risco, veredito e plano de replicação.

O padrão é 3.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

NIVEL_FICHA_RAPIDA = 1
NIVEL_ESTIMATIVAS = 2
NIVEL_COMPLETO = 3
NIVEL_PADRAO = NIVEL_COMPLETO
NIVEIS_VALIDOS = (NIVEL_FICHA_RAPIDA, NIVEL_ESTIMATIVAS, NIVEL_COMPLETO)

USO_NSI = (
    "Uso: NSI <url> [observações]. "
    "Níveis: NSI 1 <url> (ficha rápida) · NSI 2 <url> (estimativas e orçamento) · "
    "NSI 3 <url> (análise completa, padrão)."
)

# "NSI 2 https://..." ou "NSI nível 2 https://..."
_RE_NIVEL = re.compile(r"(?:^|\s)n[ií]vel\s*(\d)\b", re.IGNORECASE)
# URL com esquema ou sem ele: "exemplo.com/loja" também vale.
_RE_URL = re.compile(
    r"(?:https?://[^\s<>\"'()\[\]{}]+|(?<![\w@.-])(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,}(?:/[^\s<>\"'()\[\]{}]*)?)",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class ComandoNSI:
    """Comando de análise de ofertas já interpretado."""

    url: str
    nivel: int = NIVEL_PADRAO
    observacoes: str = ""
    texto_original: str = ""
    parametros: dict[str, Any] = field(default_factory=dict)

    @property
    def completo(self) -> bool:
        """Nível 3: inclui risco, veredito e plano de replicação."""

        return self.nivel >= NIVEL_COMPLETO

    @property
    def com_estimativas(self) -> bool:
        """Nível 2 ou 3: inclui estimativas e orçamento."""

        return self.nivel >= NIVEL_ESTIMATIVAS

    @property
    def com_coleta(self) -> bool:
        """Todos os níveis começam pela coleta."""

        return self.nivel >= NIVEL_FICHA_RAPIDA

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "nivel": self.nivel,
            "observacoes": self.observacoes,
            "texto_original": self.texto_original,
            "parametros": dict(self.parametros),
        }


def _limpar_url(bruta: str) -> str:
    """Remove pontuação de cola e normaliza o esquema."""

    limpa = bruta.strip().rstrip(".,;:!?)]}'\"")
    if "://" not in limpa:
        limpa = f"https://{limpa}"
    return limpa


def e_comando_nsi(texto: str) -> bool:
    """Diz se o texto começa com o comando NSI (case-insensitive)."""

    partes = (texto or "").strip().split(maxsplit=1)
    if not partes:
        return False
    return partes[0].strip().lower() in ("nsi", "/nsi")


def extrair_nivel(texto: str) -> int | None:
    """Acha o nível pedido no texto (``NSI 2 ...`` ou ``nível 2``)."""

    match = _RE_NIVEL.search(texto or "")
    if match:
        return int(match.group(1))

    partes = (texto or "").strip().split()
    if len(partes) >= 2:
        cabecalho = partes[0].strip().lower()
        segundo = partes[1].strip()
        if cabecalho in ("nsi", "/nsi") and segundo.isdigit():
            return int(segundo)
    return None


def interpretar_nsi(texto: str) -> tuple[ComandoNSI, str] | str:
    """Interpreta o comando.

    Devolve ``(comando, "")`` no sucesso ou a mensagem de uso/erro (``str``).
    """

    bruto = (texto or "").strip()
    if not bruto:
        return USO_NSI

    nivel = extrair_nivel(bruto)
    if nivel is not None and nivel not in NIVEIS_VALIDOS:
        return f"Nível inválido: {nivel}. Use 1, 2 ou 3.\n{USO_NSI}"

    # A URL é procurada no texto inteiro: aceita colada em qualquer frase.
    match = _RE_URL.search(bruto)
    if not match:
        return f"Não achei nenhuma URL http/https no comando.\n{USO_NSI}"

    url = _limpar_url(match.group(0))
    # Observações: o resto do texto fora do comando e da URL.
    resto = bruto[: match.start()] + " " + bruto[match.end():]
    resto = re.sub(r"(?i)\b(nsi|/nsi)\b", " ", resto)
    if nivel is not None:
        resto = re.sub(r"(?i)\bn[ií]vel\s*\d\b", " ", resto)
        resto = re.sub(r"(?i)^[\s,;:-]*\d[\s,;:-]*", " ", resto)
    observacoes = " ".join(resto.split())

    parametros = parametros_das_observacoes(observacoes)
    observacoes_limpa = _remover_parametros(observacoes)

    return (
        ComandoNSI(
            url=url,
            nivel=nivel if nivel is not None else NIVEL_PADRAO,
            observacoes=observacoes_limpa,
            texto_original=bruto,
            parametros=parametros,
        ),
        "",
    )


# ===== parâmetros numéricos opcionais =====

_RE_PARAM = re.compile(
    r"(?i)\b(pre[cç]o|ticket|comiss[aã]o|custo|frete|taxa|reembolso|cpa|ctr|cvr|cpm|"
    r"lucro_desejado|n_criativos|anuncios)\s*=\s*R?\$?\s*([\d.,]+)\s*%?"
)


def _numero(texto: str) -> float:
    """Aceita 1200, 1.200, 1.200,5 e 12,5.

    Regra: vírgula é sempre decimal; ponto é milhar quando há mais de 3
    dígitos depois dele (1.200 = 1200; 12.5 = 12.5).
    """

    limpo = texto.strip()
    if "," in limpo:
        return float(limpo.replace(".", "").replace(",", "."))
    if "." in limpo:
        partes = limpo.split(".")
        if len(partes) == 2 and len(partes[1]) == 3:
            return float(limpo.replace(".", ""))
    return float(limpo)


def _extrair_parametros(texto: str) -> dict[str, Any]:
    """Pega ``chave=valor`` das observações (dados informados pelo dono)."""

    achados: dict[str, Any] = {}
    for chave, valor in _RE_PARAM.findall(texto or ""):
        normalizada = chave.lower().strip()
        normalizada = {"preço": "preco", "preco": "preco", "anuncios": "n_criativos"}.get(
            normalizada, normalizada
        )
        try:
            numero = _numero(valor)
        except ValueError:
            continue
        achados[normalizada] = numero
    return achados


def _remover_parametros(texto: str) -> str:
    """Tira os ``chave=valor`` das observações, deixando o texto livre."""

    return " ".join(_RE_PARAM.sub(" ", texto or "").split())


# ===== dados que o dono viu, em linguagem natural ("vi 40 anúncios ativos") =====

_RE_ANUNCIOS = re.compile(r"(?i)\b(\d[\d.]*)\s*an[uú]ncios?\b")
_RE_DIAS = re.compile(r"(?i)(?:\bh[aá]\s*(\d+)\s*dias?\b|\b(\d+)\s*dias?\s*no\s*ar\b)")
_RE_VERSOES = re.compile(r"(?i)\b(\d+)\s*(?:vers[oõ]es|varia[cç][oõ]es|criativos)\b")


def _informados(texto: str) -> dict[str, Any]:
    achados: dict[str, Any] = {}
    if (m := _RE_ANUNCIOS.search(texto or "")) is not None:
        achados["anuncios_ativos"] = _numero(m.group(1))
    if (m := _RE_DIAS.search(texto or "")) is not None:
        achados["dias_no_ar"] = float(m.group(1) or m.group(2))
    if (m := _RE_VERSOES.search(texto or "")) is not None:
        achados["versoes"] = float(m.group(1))
    return achados


def parametros_das_observacoes(texto: str) -> dict[str, Any]:
    """Tudo que o dono informou nas observações: ``chave=valor`` e frases como "vi 40 anúncios"."""

    return {**_informados(texto), **_extrair_parametros(texto)}
