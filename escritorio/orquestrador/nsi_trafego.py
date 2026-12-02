"""ANALISTA DE TRÁFEGO E ESCALA do agente NSI.

Duas camadas, nesta ordem:

1. **Determinístico** (o coletor já entregou): classifica a origem pela URL e
   pelas UTMs, e lista os sinais de escala encontrados no HTML. É a base
   confiável — nada aqui depende de IA.
2. **LLM local (Ollama)**: organiza a leitura, explica o que cada sinal
   indica e lista as lacunas. Se o Ollama não estiver disponível, o bloco
   continua com a camada determinística e registra a limitação — o pipeline
   nunca quebra por falta de IA.

Regra da especificação: sem dado, "indisponível". Nenhuma métrica de campanha
é inventada (anúncios ativos, gasto, alcance, CTR, ROAS) porque elas só
existem no Gerenciador de Anúncios ou na conta do dono.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from ..ia.nsi_schema import FichaOferta
from ..ia.prompts_nsi import (
    ESQUEMA_TRAFEGO,
    montar_prompt_trafego,
)
from .nsi_numeros import lista_sem_numeros, numeros_do_contexto, sem_numeros_inventados

logger = logging.getLogger(__name__)

# Origem de tráfego: (rótulo, padrões de utm/referrer). A ordem é a ordem de
# precedência da leitura: a primeira categoria que casa define a origem.
ORIGENS_CONHECIDAS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("busca paga", ("utm_source=google", "utm_source=bing", "gclid", "fbclid", "msclkid", "ttclid")),
    ("social", ("utm_source=facebook", "utm_source=instagram", "utm_source=tiktok", "utm_source=linkedin",
                "utm_source=twitter", "utm_source=youtube")),
    ("e-mail", ("utm_source=email", "utm_source=newsletter", "utm_medium=email")),
    ("referral", ("utm_source=", "utm_medium=referral")),
    ("busca orgânica", ("utm_medium=organic", "gsc", "google.com/organic")),
    ("display", ("utm_medium=display", "utm_medium=banner", "programmatic")),
)


@dataclass(slots=True)
class ResultadoTrafego:
    """Leitura de tráfego e escala: origens, sinais, UTMs e lacunas."""

    origens: list[dict[str, str]] = field(default_factory=list)
    sinais: list[dict[str, str]] = field(default_factory=list)
    utms: list[str] = field(default_factory=list)
    lacunas: list[str] = field(default_factory=list)
    origem_deterministica: bool = True
    linhas: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return bool(self.origens or self.sinais)

    def to_dict(self) -> dict[str, Any]:
        return {
            "origens": list(self.origens),
            "sinais": list(self.sinais),
            "utms": list(self.utms),
            "lacunas": list(self.lacunas),
            "origem_deterministica": self.origem_deterministica,
            "linhas": list(self.linhas),
        }


class AnalistaTrafego:
    """Lê origem de tráfego e sinais de escala da página da oferta."""

    def __init__(self, client: Any | None = None, model: str = "qwen3:4b-instruct") -> None:
        self.client = client
        self.model = model

    # ------------------------------------------------------------- determinístico

    def _origem_deterministica(self, ficha: FichaOferta) -> list[dict[str, str]]:
        """Classifica a origem pela URL e UTMs, sem IA."""

        origens: list[dict[str, str]] = []
        for rotulo, padroes in ORIGENS_CONHECIDAS:
            contexto = " ".join(ficha.utms).lower()
            for padrao in padroes:
                if padrao in contexto:
                    origens.append({
                        "origem": rotulo,
                        "evidencia": padrao,
                        "fonte": "utm",
                    })
                    break
        if not origens:
            origens.append({
                "origem": "direto",
                "evidencia": "sem UTM na URL",
                "fonte": "url",
            })
        return origens

    def _lacunas_base(self, ficha: FichaOferta) -> list[str]:
        """O que não dá para saber com a página pública."""

        lacunas = [
            "Origem real do tráfego: indisponível — exige o Gerenciador de Anúncios ou "
            "a analytics da plataforma, não a página pública.",
            "Anúncios ativos, dias no ar e número de versões: indisponível — "
            "exigem acesso à conta do dono.",
            "Gasto, alcance, CTR, CPC e ROAS: indisponível — ficam no painel de anúncios.",
        ]
        if any("Google Tag Manager" in p for p in ficha.pixels) or any("GTM" in t for t in ficha.tags):
            lacunas.append(
                "Pixels carregados por GTM ou por web pixel podem não aparecer no HTML: "
                "confirme no Gerenciador de Anúncios."
            )
        if not ficha.utms:
            lacunas.append(
                "UTMs observadas: indisponível — a URL de entrada não traz parâmetro de campanha."
            )
        return lacunas

    # ------------------------------------------------------------- análise

    def analisar(self, ficha: FichaOferta, *, observacoes: str = "") -> ResultadoTrafego:
        """Análise determinística (sempre). O LLM entra depois, se houver."""

        resultado = ResultadoTrafego(
            origens=self._origem_deterministica(ficha),
            sinais=list(ficha.sinais_escala),
            utms=list(ficha.utms),
            lacunas=self._lacunas_base(ficha),
        )
        resultado.linhas = [
            f"{len(resultado.origens)} origem(ns) observada(s), "
            f"{len(resultado.sinais)} sinal(is) de escala, "
            f"{len(resultado.utms)} UTM(s) na URL.",
        ]
        return resultado

    async def analisar_com_llm(
        self,
        ficha: FichaOferta,
        *,
        observacoes: str = "",
        observacoes_llm: list[str] | None = None,
    ) -> ResultadoTrafego:
        """Análise com o LLM local. Sem Ollama, devolve a camada determinística."""

        base = self.analisar(ficha, observacoes=observacoes)
        if self.client is None:
            base.linhas.append(
                "Leitura de tráfego feita só pela coleta determinística "
                "(cliente Ollama não configurado nesta execução)."
            )
            return base

        prompt = montar_prompt_trafego(
            url=ficha.url,
            nome_oferta=ficha.nome.valor,
            utms=list(ficha.utms),
            pixels=list(ficha.pixels),
            tags=list(ficha.tags),
            stack=list(ficha.stack),
            sinais=list(ficha.sinais_escala),
            origens=list(base.origens),
            observacoes=observacoes,
        )

        try:
            payload = await self.client.chat_json_livre(
                self.model,
                [{"role": "system", "content": prompt}],
                json_schema=ESQUEMA_TRAFEGO,
            )
        except Exception as exc:
            logger.warning("ANALISTA DE TRÁFEGO: Ollama indisponível (%s). Mantido o determinístico.", exc)
            base.linhas.append(
                f"Leitura do LLM indisponível ({exc}); vale a camada determinística."
            )
            return base

        # Números permitidos: só os que o contexto que foi dado ao LLM tem.
        permitidos = numeros_do_contexto(*ficha.utms, *ficha.stack, *ficha.pixels)

        base.origens = (
            _lista_de_objetos(payload.get("origens"), ("origem", "evidencia", "fonte"), permitidos)
            or base.origens
        )
        base.sinais = (
            _lista_de_objetos(payload.get("sinais"), ("sinal", "indica", "fonte"), permitidos)
            or base.sinais
        )
        base.utms = [str(item) for item in payload.get("utms", []) if str(item).strip()] or base.utms
        lacunas_llm = lista_sem_numeros(payload.get("lacunas"), permitidos)
        base.lacunas = _une(lacunas_llm, base.lacunas)
        base.origem_deterministica = False
        base.linhas.append(
            f"Leitura do LLM aplicada sobre {len(base.origens)} origem(ns) e "
            f"{len(base.sinais)} sinal(is) confirmados na página."
        )
        if observacoes_llm:
            base.linhas.extend(observacoes_llm)
        return base


def _lista_de_objetos(
    bruto: Any,
    chaves: tuple[str, ...],
    permitidos: set[str] | None = None,
) -> list[dict[str, str]]:
    """Normaliza a lista de objetos que veio do LLM."""

    if not isinstance(bruto, list):
        return []
    achados: list[dict[str, str]] = []
    for item in bruto:
        if not isinstance(item, dict):
            continue
        linha = {chave: str(item.get(chave, "") or "").strip() for chave in chaves}
        if permitidos is not None:
            linha = {
                chave: sem_numeros_inventados(valor, permitidos)
                for chave, valor in linha.items()
            }
        if any(linha.values()):
            achados.append(linha)
    return achados


def _une(primeira: list[str], segunda: list[str]) -> list[str]:
    """Une listas sem repetir, preservando a ordem."""

    vista: set[str] = set()
    saida: list[str] = []
    for item in [*primeira, *segunda]:
        if item and item not in vista:
            vista.add(item)
            saida.append(item)
    return saida


__all__ = ["AnalistaTrafego", "ORIGENS_CONHECIDAS", "ResultadoTrafego"]
