"""Schema de métricas do agente NSI: todo número carrega origem e confiança.

Regra da especificação (docs/agente_nsi_ofertas.md, regra 4): todo número do
relatório leva uma etiqueta de origem — ``medido`` | ``estimado`` |
``informado_pelo_dono`` | ``indisponivel`` — e nunca se inventa número.

:class:`Metrica` é o container: guarda o valor, a etiqueta de origem, a
confiança (0 a 1) e de onde veio (URL, campo do HTML, planilha do dono).
:class:`Medidor` é o ajudante que cria métricas já com a etiqueta certa.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

# ===== etiquetas de origem =====

ORIGEM_MEDIDO = "medido"
ORIGEM_ESTIMADO = "estimado"
ORIGEM_INFORMADO = "informado_pelo_dono"
ORIGEM_INDISPONIVEL = "indisponivel"

ORIGENS_VALIDAS = (ORIGEM_MEDIDO, ORIGEM_ESTIMADO, ORIGEM_INFORMADO, ORIGEM_INDISPONIVEL)

# Confiança por origem: o que o HTML mostra é medido; uma premissa de config
# é estimada e vale menos; o que o dono disse é informado (confia no dono,
# mas ainda não é medido por ferramenta).
CONFIANCA_PADRAO: dict[str, float] = {
    ORIGEM_MEDIDO: 0.9,
    ORIGEM_INFORMADO: 0.6,
    ORIGEM_ESTIMADO: 0.3,
    ORIGEM_INDISPONIVEL: 0.0,
}

TEXTO_INDISPONIVEL = "indisponível"


@dataclass(frozen=True, slots=True)
class Metrica:
    """Um número com origem e confiança. ``None`` significa indisponível."""

    valor: float | None
    origem: str = ORIGEM_INDISPONIVEL
    confianca: float = 0.0
    fonte: str = ""
    unidade: str = ""
    nota: str = ""

    def __post_init__(self) -> None:
        if self.origem not in ORIGENS_VALIDAS:
            raise ValueError(f"Origem inválida: {self.origem!r}. Use uma de {ORIGENS_VALIDAS}.")
        if not 0.0 <= self.confianca <= 1.0:
            raise ValueError(f"Confiança fora de 0 a 1: {self.confianca!r}.")
        if self.valor is None and self.origem != ORIGEM_INDISPONIVEL:
            raise ValueError("Valor ausente só pode ter origem 'indisponivel'.")
        if self.valor is not None and not math.isfinite(float(self.valor)):
            raise ValueError(f"Valor não finito: {self.valor!r}.")

    @property
    def disponivel(self) -> bool:
        return self.valor is not None

    @property
    def numero(self) -> float | None:
        return float(self.valor) if self.valor is not None else None

    def formatado(self, casas: int = 2, prefixo: str = "") -> str:
        """Texto para o relatório: o número com a etiqueta, ou 'indisponível'."""

        if self.valor is None:
            return TEXTO_INDISPONIVEL
        numero = float(self.valor)
        if casas == 0:
            texto = f"{numero:,.0f}"
        else:
            texto = f"{numero:,.{casas}f}"
        texto = texto.replace(",", "X").replace(".", ",").replace("X", ".")
        unidade = f" {self.unidade}" if self.unidade else ""
        return f"{prefixo}{texto}{unidade} [{self.origem}]"

    def to_dict(self) -> dict[str, Any]:
        return {
            "valor": self.valor,
            "origem": self.origem,
            "confianca": round(self.confianca, 2),
            "fonte": self.fonte,
            "unidade": self.unidade,
            "nota": self.nota,
        }


@dataclass(frozen=True, slots=True)
class TextoOrigem:
    """Um texto com origem e confiança (nome da oferta, garantia, urgência).

    Mesmo contrato de :class:`Metrica`, mas para valores que não são número.
    A regra da especificação é a mesma: nada de texto sem origem.
    """

    valor: str = ""
    origem: str = ORIGEM_INDISPONIVEL
    confianca: float = 0.0
    fonte: str = ""
    nota: str = ""

    def __post_init__(self) -> None:
        if self.origem not in ORIGENS_VALIDAS:
            raise ValueError(f"Origem inválida: {self.origem!r}. Use uma de {ORIGENS_VALIDAS}.")
        if not 0.0 <= self.confianca <= 1.0:
            raise ValueError(f"Confiança fora de 0 a 1: {self.confianca!r}.")
        if not self.valor and self.origem != ORIGEM_INDISPONIVEL:
            raise ValueError("Texto ausente só pode ter origem 'indisponivel'.")

    @property
    def disponivel(self) -> bool:
        return bool(self.valor)

    def formatado(self) -> str:
        if not self.valor:
            return TEXTO_INDISPONIVEL
        return f"{self.valor} [{self.origem}]"

    def to_dict(self) -> dict[str, Any]:
        return {
            "valor": self.valor,
            "origem": self.origem,
            "confianca": round(self.confianca, 2),
            "fonte": self.fonte,
            "nota": self.nota,
        }


class Medidor:
    """Cria métricas com a etiqueta e a confiança da origem, sem repetição."""

    def __init__(self, confiancas: dict[str, float] | None = None) -> None:
        self._confiancas = dict(CONFIANCA_PADRAO)
        if confiancas:
            self._confiancas.update(confiancas)

    def medido(
        self,
        valor: float | None,
        *,
        fonte: str = "",
        unidade: str = "",
        nota: str = "",
        confianca: float | None = None,
    ) -> Metrica:
        """Dado que veio da página (HTML, meta tag, script)."""

        return self._cria(valor, ORIGEM_MEDIDO, fonte, unidade, nota, confianca)

    def informado(
        self,
        valor: float | None,
        *,
        fonte: str = "",
        unidade: str = "",
        nota: str = "",
        confianca: float | None = None,
    ) -> Metrica:
        """Dado que o dono colou (observações, parâmetros, planilha dele)."""

        return self._cria(valor, ORIGEM_INFORMADO, fonte, unidade, nota, confianca)

    def estimado(
        self,
        valor: float | None,
        *,
        fonte: str = "",
        unidade: str = "",
        nota: str = "",
        confianca: float | None = None,
    ) -> Metrica:
        """Cálculo do agente a partir de premissas de config."""

        return self._cria(valor, ORIGEM_ESTIMADO, fonte, unidade, nota, confianca)

    def indisponivel(self, *, fonte: str = "", nota: str = "") -> Metrica:
        """Não há dado. Nunca substitui por zero."""

        return Metrica(
            valor=None,
            origem=ORIGEM_INDISPONIVEL,
            confianca=0.0,
            fonte=fonte,
            nota=nota,
        )

    # ----- textos (nome da oferta, garantia, urgência, prova social) -----

    def texto_medido(self, valor: str | None, *, fonte: str = "", nota: str = "") -> TextoOrigem:
        """Texto que veio da página."""

        if not valor:
            return TextoOrigem(origem=ORIGEM_INDISPONIVEL, fonte=fonte, nota=nota)
        return TextoOrigem(
            valor=valor,
            origem=ORIGEM_MEDIDO,
            confianca=self._confiancas[ORIGEM_MEDIDO],
            fonte=fonte,
            nota=nota,
        )

    def texto_informado(self, valor: str | None, *, fonte: str = "", nota: str = "") -> TextoOrigem:
        """Texto que o dono informou."""

        if not valor:
            return TextoOrigem(origem=ORIGEM_INDISPONIVEL, fonte=fonte, nota=nota)
        return TextoOrigem(
            valor=valor,
            origem=ORIGEM_INFORMADO,
            confianca=self._confiancas[ORIGEM_INFORMADO],
            fonte=fonte,
            nota=nota,
        )

    def texto_indisponivel(self, *, fonte: str = "", nota: str = "") -> TextoOrigem:
        """Texto ausente."""

        return TextoOrigem(origem=ORIGEM_INDISPONIVEL, fonte=fonte, nota=nota)

    def _cria(
        self,
        valor: float | None,
        origem: str,
        fonte: str,
        unidade: str,
        nota: str,
        confianca: float | None,
    ) -> Metrica:
        if valor is None:
            return self.indisponivel(fonte=fonte, nota=nota)
        confianca_final = self._confiancas.get(origem, 0.3) if confianca is None else confianca
        return Metrica(
            valor=float(valor),
            origem=origem,
            confianca=confianca_final,
            fonte=fonte,
            unidade=unidade,
            nota=nota,
        )


# ===== atalhos =====

def metrica_indisponivel(nota: str = "") -> Metrica:
    return Metrica(valor=None, origem=ORIGEM_INDISPONIVEL, confianca=0.0, nota=nota)


def metricas_para_dict(metricas: dict[str, Metrica]) -> dict[str, Any]:
    """Serializa um mapa de métricas para o JSON do relatório."""

    return {chave: metrica.to_dict() for chave, metrica in metricas.items()}


@dataclass(slots=True)
class FichaOferta:
    """O que o COLETOR extrai da página (tudo com origem)."""

    url: str
    url_final: str = ""
    status_http: int = 0
    nome: TextoOrigem = field(
        default_factory=lambda: TextoOrigem(origem=ORIGEM_INDISPONIVEL)
    )
    preco: Metrica = field(default_factory=metrica_indisponivel)
    preco_original: Metrica = field(default_factory=metrica_indisponivel)
    comissao: Metrica = field(default_factory=metrica_indisponivel)
    garantia: TextoOrigem = field(
        default_factory=lambda: TextoOrigem(origem=ORIGEM_INDISPONIVEL)
    )
    urgencia: TextoOrigem = field(
        default_factory=lambda: TextoOrigem(origem=ORIGEM_INDISPONIVEL)
    )
    prova_social: TextoOrigem = field(
        default_factory=lambda: TextoOrigem(origem=ORIGEM_INDISPONIVEL)
    )
    plataforma: str = ""
    checkout: str = ""
    stack: list[str] = field(default_factory=list)
    pixels: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    utms: list[str] = field(default_factory=list)
    cnpj: str = ""
    contatos: list[str] = field(default_factory=list)
    politicas: list[str] = field(default_factory=list)
    avisos_legais: list[str] = field(default_factory=list)
    links_funil: list[dict[str, str]] = field(default_factory=list)
    origem_trafego: list[dict[str, str]] = field(default_factory=list)
    sinais_escala: list[dict[str, str]] = field(default_factory=list)
    limitacoes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "url_final": self.url_final,
            "status_http": self.status_http,
            "nome": self.nome.to_dict(),
            "preco": self.preco.to_dict(),
            "preco_original": self.preco_original.to_dict(),
            "comissao": self.comissao.to_dict(),
            "garantia": self.garantia.to_dict(),
            "urgencia": self.urgencia.to_dict(),
            "prova_social": self.prova_social.to_dict(),
            "plataforma": self.plataforma,
            "checkout": self.checkout,
            "stack": list(self.stack),
            "pixels": list(self.pixels),
            "tags": list(self.tags),
            "utms": list(self.utms),
            "cnpj": self.cnpj,
            "contatos": list(self.contatos),
            "politicas": list(self.politicas),
            "avisos_legais": list(self.avisos_legais),
            "links_funil": list(self.links_funil),
            "origem_trafego": list(self.origem_trafego),
            "sinais_escala": list(self.sinais_escala),
            "limitacoes": list(self.limitacoes),
        }
