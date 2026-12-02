"""Integração do agente NSI com o pipeline de ofertas existente.

O pipeline de ofertas (``escritorio/orquestrador/offers.py``) recebe
``OfferCandidate``, valida e persiste no SQLite local com o score 0-100 de
pesos 30/20/20/15/15. O NSI produz uma ficha muito mais rica (pilha, pixels,
UTMs, sinais, checkout), mas no formato do schema de oferta.

Este módulo é a ponte: transforma a ``FichaOferta`` do NSI em
``OfferCandidate`` e devolve as linhas que faltam para o registro ficar
completo. O que não existe no HTML fica **indisponível** — nunca zero, nunca
chute.

Nada é inventado e nenhuma credencial entra aqui.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from ..ia.nsi_schema import FichaOferta
from .offers import OfferCandidate, TICKET_BANDS

logger = logging.getLogger(__name__)

# Nicho provisório quando a página não expõe um. Não é inferência de mercado:
# é o rótulo "indisponível" em forma de campo obrigatório do schema.
NICHO_INDISPONIVEL = "indisponivel"

# Sinais que o pipeline de ofertas entende (max 3 contam, 5 pontos cada).
SINAIS_CONHECIDOS = ("ctr_alto", "urgencia", "prova_social", "pixel", "desconto", "garantia")


@dataclass(slots=True)
class ResultadoIntegracao:
    """O que foi integrado no pipeline de ofertas e o que ficou de fora."""

    candidato: OfferCandidate | None = None
    linhas: list[str] = field(default_factory=list)
    campos_indisponiveis: list[str] = field(default_factory=list)
    erros: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.candidato is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "candidato": self.candidato.model_dump() if self.candidato else None,
            "linhas": list(self.linhas),
            "campos_indisponiveis": list(self.campos_indisponiveis),
            "erros": list(self.erros),
        }


def _faixa_ticket(preco: float) -> str:
    """Faixa de ticket do schema de ofertas."""

    for faixa, (baixo, alto) in TICKET_BANDS.items():
        if baixo <= preco < alto:
            return faixa
    return "high_ticket"


def _sinais(ficha: FichaOferta) -> list[str]:
    """Traduz os sinais do NSI para os rótulos que o scorer conhece."""

    achados: list[str] = []
    if ficha.urgencia.disponivel:
        achados.append("urgencia")
    if ficha.prova_social.disponivel:
        achados.append("prova_social")
    if ficha.pixels:
        achados.append("pixel")
    if ficha.preco.disponivel and ficha.preco_original.disponivel:
        if (ficha.preco.numero or 0.0) < (ficha.preco_original.numero or 0.0):
            achados.append("desconto")
    if ficha.garantia.disponivel:
        achados.append("garantia")
    return [sinal for sinal in achados if sinal in SINAIS_CONHECIDOS][:20]


def ficha_para_candidato(
    ficha: FichaOferta,
    *,
    nicho: str = "",
    comissao: float | None = None,
    taxa_comissao: float | None = None,
) -> ResultadoIntegracao:
    """Transforma a ficha do NSI em candidato do pipeline de ofertas.

    O schema exige nome, nicho, preço e comissão. Quando o HTML não traz o
    preço, a integração para no erro explícito — o schema não aceita
    invenção, e ``preco=0`` quebraria a conta do scorer.
    """

    resultado = ResultadoIntegracao()

    nome = ficha.nome.valor.strip() if ficha.nome.disponivel else ""
    if not nome:
        resultado.erros.append(
            "Nome da oferta indisponível no HTML: o schema de ofertas exige nome com "
            "pelo menos 3 caracteres. Informe o nome nas observações do comando."
        )
        return resultado

    if not ficha.preco.disponivel:
        resultado.erros.append(
            "Preço indisponível no HTML: o schema de ofertas exige preço. "
            "Informe preço= nas observações do comando."
        )
        return resultado

    preco = float(ficha.preco.numero or 0.0)
    if preco <= 0:
        resultado.erros.append("Preço inválido para o schema de ofertas.")
        return resultado

    comissao_valor = comissao
    if comissao_valor is None and ficha.comissao.disponivel:
        comissao_valor = float(ficha.comissao.numero or 0.0)
    taxa = taxa_comissao
    if taxa is None and comissao_valor and preco > 0:
        taxa = round(min(1.0, comissao_valor / preco), 4)

    if comissao_valor is None:
        comissao_valor = 0.0
        resultado.campos_indisponiveis.append(
            "comissão: indisponível no HTML — o score de comissão fica em 0 "
            "(o aviso fica registrado no relatório do pipeline)"
        )

    resultado.candidato = OfferCandidate(
        name=nome,
        niche=(nicho.strip() or NICHO_INDISPONIVEL),
        price=preco,
        commission=round(float(comissao_valor), 2),
        commission_rate=float(taxa or 0.0),
        platform=(ficha.checkout or (ficha.stack[0] if ficha.stack else "")),
        affiliate_status="DESCONHECIDO",
        region="BR",
        source_url=ficha.url_final or ficha.url,
        ticket_band=_faixa_ticket(preco),
        signals=_sinais(ficha),
        extra={
            "nsi_utms": list(ficha.utms),
            "nsi_pixels": list(ficha.pixels),
            "nsi_stack": list(ficha.stack),
            "nsi_sinais_escala": list(ficha.sinais_escala),
            "nsi_origem_trafego": list(ficha.origem_trafego),
        },
    )

    resultado.linhas = [
        f"nome: {nome}",
        f"preço: {ficha.preco.formatado(prefixo='R$ ')}",
        f"faixa de ticket: {_faixa_ticket(preco)}",
        f"sinais repassados ao scorer: {', '.join(_sinais(ficha)) or 'nenhum'}",
        f"origem no pipeline: {ficha.checkout or (ficha.stack[0] if ficha.stack else 'indisponível')}",
    ]
    if resultado.campos_indisponiveis:
        resultado.linhas.extend(resultado.campos_indisponiveis)
    return resultado


__all__ = [
    "NICHO_INDISPONIVEL",
    "ResultadoIntegracao",
    "SINAIS_CONHECIDOS",
    "ficha_para_candidato",
]
