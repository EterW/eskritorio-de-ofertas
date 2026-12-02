"""RED TEAM do agente NSI: o que pode dar errado com a oferta.

O RED TEAM é um revisor crítico que **só avisa**. Ele nunca bloqueia a
análise, nunca altera o veredito por conta própria e nunca inventa regra de
plataforma, lei ou dado de mercado.

Duas camadas:

1. **Determinística**: política de anúncios (avisos legais no HTML), risco
   legal a verificar (CDC/ANVISA/CONAR quando o caso couber), oferta fraca
   (sem preço, sem prova social, sem urgência), saturação (muitos sinais de
   escala ao mesmo tempo) e os invalidadores do veredito. É a base confiável.
2. **LLM local (Ollama)**: organiza os riscos por gravidade, descreve a
   fragilidade da estrutura e acrescenta o que o determinístico não enxerga.
   Sem Ollama, o bloco continua com a camada determinística.

O ``RevisorRisco`` do veredito continua sendo a fonte da **penalidade** na
nota. Este módulo é o relatório humano do mesmo assunto — os dois apontam
para os mesmos fatos, com finalidades diferentes.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from ..ia.nsi_schema import FichaOferta
from ..ia.prompts_nsi import ESQUEMA_RED_TEAM, montar_prompt_red_team
from .nsi_numeros import lista_sem_numeros, numeros_do_contexto, sem_numeros_inventados

logger = logging.getLogger(__name__)

NIVEL_ALTO = "alto"
NIVEL_MEDIO = "medio"
NIVEL_BAIXO = "baixo"

_NIVEIS = (NIVEL_ALTO, NIVEL_MEDIO, NIVEL_BAIXO)


@dataclass(slots=True)
class RiscoRedTeam:
    """Um achado do RED TEAM. Avisa, não bloqueia."""

    tipo: str
    nivel: str
    descricao: str
    o_que_verificar: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "tipo": self.tipo,
            "nivel": self.nivel,
            "descricao": self.descricao,
            "o_que_verificar": self.o_que_verificar,
        }


@dataclass(slots=True)
class ResultadoRedTeam:
    """Resultado da revisão: riscos, fragilidades, invalidadores e avisos."""

    riscos: list[RiscoRedTeam] = field(default_factory=list)
    fragilidades: list[str] = field(default_factory=list)
    invalidadores: list[str] = field(default_factory=list)
    avisos_legais: list[str] = field(default_factory=list)
    conclusao: str = ""
    linhas: list[str] = field(default_factory=list)
    llm_aplicado: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "riscos": [r.to_dict() for r in self.riscos],
            "fragilidades": list(self.fragilidades),
            "invalidadores": list(self.invalidadores),
            "avisos_legais": list(self.avisos_legais),
            "conclusao": self.conclusao,
            "linhas": list(self.linhas),
            "llm_aplicado": self.llm_aplicado,
        }


class RedTeam:
    """Revisor crítico do agente NSI: aponta, explica, não bloqueia."""

    def __init__(self, client: Any | None = None, model: str = "qwen3:4b-instruct") -> None:
        self.client = client
        self.model = model

    # ------------------------------------------------------------- determinístico

    def _riscos_deterministicos(self, ficha: FichaOferta) -> list[RiscoRedTeam]:
        """Os riscos que dá para ver nos fatos coletados."""

        riscos: list[RiscoRedTeam] = []

        # 1) Política de anúncios: avisos legais que costumam barrar peça.
        if ficha.avisos_legais:
            riscos.append(RiscoRedTeam(
                tipo="política de anúncios",
                nivel=NIVEL_ALTO,
                descricao=(
                    f"A página traz {len(ficha.avisos_legais)} aviso(s) que costumam barrar "
                    f"anúncio: {'; '.join(ficha.avisos_legais[:3])}."
                ),
                o_que_verificar="Leia a política atual da plataforma e ajuste a peça antes de subir.",
            ))

        # 2) Oferta fraca: sem preço, sem prova social, sem urgência.
        if not ficha.preco.disponivel:
            riscos.append(RiscoRedTeam(
                tipo="oferta fraca",
                nivel=NIVEL_ALTO,
                descricao="Nenhum preço visível no HTML: não dá para calcular margem nem orçamento.",
                o_que_verificar="Confirme o preço na página ou peça ao dono para informar.",
            ))
        elif not ficha.prova_social.disponivel and not ficha.urgencia.disponivel:
            riscos.append(RiscoRedTeam(
                tipo="oferta fraca",
                nivel=NIVEL_MEDIO,
                descricao="Sem prova social e sem urgência no texto: o gancho precisa de mais trabalho.",
                o_que_verificar="Peça depoimentos autorizados ou defina um prazo real.",
            ))

        # 3) Fragilidade de rastreamento: sem pixel, o teste não fecha.
        if not ficha.pixels and not ficha.tags:
            riscos.append(RiscoRedTeam(
                tipo="rastreamento",
                nivel=NIVEL_ALTO,
                descricao="Nenhum pixel ou tag de rastreamento encontrado: sem isso não dá para "
                          "medir clique, conversão nem CPA.",
                o_que_verificar="Confirme se existe pixel de plataforma ou container GTM carregado "
                                "após a página carregar (o HTML sozinho não prova ausência).",
            ))

        # 4) Saturação: muitos sinais ao mesmo tempo.
        if len(ficha.sinais_escala) >= 4:
            riscos.append(RiscoRedTeam(
                tipo="saturação",
                nivel=NIVEL_MEDIO,
                descricao=f"{len(ficha.sinais_escala)} sinais de escala ao mesmo tempo: "
                          "o nicho pode estar concorrido.",
                o_que_verificar="Check de concorrência antes de escalar o orçamento.",
            ))

        # 5) Sem checkout visível: o funil não fecha na página.
        if not ficha.checkout:
            riscos.append(RiscoRedTeam(
                tipo="funil incompleto",
                nivel=NIVEL_MEDIO,
                descricao="Nenhum checkout identificado no HTML: o caminho até a compra é opaco.",
                o_que_verificar="Abra a página em modo logado e siga o botão de compra até o checkout.",
            ))

        # 6) Identificação: sem CNPJ o risco de oferta irregular sobe.
        if not ficha.cnpj:
            riscos.append(RiscoRedTeam(
                tipo="identificação do vendedor",
                nivel=NIVEL_MEDIO,
                descricao="Nenhum CNPJ visível na página: a identificação do vendedor é "
                          "indisponível.",
                o_que_verificar="Confira CNPJ e dados do vendedor nas políticas ou no rodapé "
                                "depois de a página carregar por completo.",
            ))

        return riscos

    def _invalidadores(self, ficha: FichaOferta) -> list[str]:
        """O que mudaria o veredito. É o coração do RED TEAM."""

        invalidadores = [
            "Se o preço real for menor que o exibido na página, a margem cai e o CPA alvo "
            "deixa de fechar.",
            "Se a taxa e o reembolso reais da plataforma forem maiores que a premissa da "
            "config (estimado), o CPA de equilíbrio sobe.",
            "Se a página não for a página de venda final (for uma vitrine, um blog ou um "
            "intermediário), o funil e o payout mudam.",
            "Se o pixel não disparar evento de conversão, o CPA real fica indisponível e "
            "o teste não fecha.",
        ]
        if ficha.urgencia.disponivel:
            invalidadores.append(
                "Se a urgência mostrada ('"
                f"{ficha.urgencia.valor}') for de campanha encerrada, o gancho está velho."
            )
        if ficha.preco_original.disponivel and ficha.preco.disponivel:
            invalidadores.append(
                "Se o preço original riscado não for real, o desconto é artificial e a "
                "percepção de valor cai."
            )
        invalidadores.append(
            "Se a política da plataforma de anúncio proibir o produto (saúde, finance, "
            "emagrecimento), o teste não sobe — precisa de verificação humana."
        )
        return invalidadores

    def _fragilidades(self, ficha: FichaOferta) -> list[str]:
        """Pontos fracos da estrutura da oferta."""

        fragilidades: list[str] = []
        if not ficha.garantia.disponivel:
            fragilidades.append("Sem garantia visível: objeção de risco não está tratada na página.")
        if not ficha.prova_social.disponivel:
            fragilidades.append("Sem prova social visível: a promessa não tem lastro na própria página.")
        if not ficha.urgencia.disponivel:
            fragilidades.append("Sem urgência visível: falta motivo para decidir agora.")
        if not ficha.links_funil:
            fragilidades.append("Nenhum link de carrinho/checkout visível no HTML.")
        if not ficha.sinais_escala:
            fragilidades.append("Nenhum sinal de escala observado: a oferta parece não rodando.")
        if len(ficha.stack) > 3:
            fragilidades.append(
                f"Stack com {len(ficha.stack)} itens ({', '.join(ficha.stack[:4])}): "
                "replicar essa combinação é mais caro e lento."
            )
        if not fragilidades:
            fragilidades.append("Nenhuma fragilidade estrutural evidente nos dados coletados.")
        return fragilidades

    # ------------------------------------------------------------- análise

    def revisar(self, ficha: FichaOferta, *, observacoes: str = "") -> ResultadoRedTeam:
        """Revisão determinística. É o piso do que o RED TEAM entrega."""

        resultado = ResultadoRedTeam(
            riscos=self._riscos_deterministicos(ficha),
            fragilidades=self._fragilidades(ficha),
            invalidadores=self._invalidadores(ficha),
            avisos_legais=list(ficha.avisos_legais),
        )
        resultado.linhas = [
            f"{r.nivel.upper()}: {r.tipo} — {r.descricao}" for r in resultado.riscos
        ]
        if not resultado.riscos:
            resultado.linhas.append("Nenhum risco objetivo encontrado nos dados coletados.")
        resultado.linhas.append(
            "O RED TEAM só avisa: nenhum achado bloqueia a análise nem o veredito."
        )
        return resultado

    async def revisar_com_llm(
        self,
        ficha: FichaOferta,
        *,
        observacoes: str = "",
    ) -> ResultadoRedTeam:
        """Revisão com o LLM local. Sem Ollama, devolve a camada determinística."""

        base = self.revisar(ficha, observacoes=observacoes)
        if self.client is None:
            base.linhas.append(
                "Revisão feita só pela camada determinística "
                "(cliente Ollama não configurado nesta execução)."
            )
            return base

        prompt = montar_prompt_red_team(
            url=ficha.url,
            nome_oferta=ficha.nome.valor,
            preco=ficha.preco.formatado(prefixo="R$ "),
            comissao=ficha.comissao.formatado(prefixo="R$ "),
            garantia=ficha.garantia.formatado(),
            urgencia=ficha.urgencia.formatado(),
            prova_social=ficha.prova_social.formatado(),
            stack=list(ficha.stack),
            checkout=ficha.checkout,
            sinais=list(ficha.sinais_escala),
            avisos_legais=list(ficha.avisos_legais),
            politicas=list(ficha.politicas),
            cnpj=ficha.cnpj,
            contatos=list(ficha.contatos),
            links_funil=list(ficha.links_funil),
            observacoes=observacoes,
        )

        try:
            payload = await self.client.chat_json_livre(
                self.model,
                [{"role": "system", "content": prompt}],
                json_schema=ESQUEMA_RED_TEAM,
            )
        except Exception as exc:
            logger.warning("RED TEAM: Ollama indisponível (%s). Mantido o determinístico.", exc)
            base.linhas.append(
                f"Revisão do LLM indisponível ({exc}); vale a camada determinística."
            )
            return base

        # Números permitidos: só os que o contexto que foi dado ao LLM tem.
        permitidos = numeros_do_contexto(
            ficha.preco.formatado(),
            ficha.preco_original.formatado(),
            ficha.comissao.formatado(),
            *ficha.avisos_legais,
        )

        riscos_llm = _riscos_do_llm(payload.get("riscos"), permitidos)
        base.riscos = _une_riscos(riscos_llm, base.riscos)
        base.fragilidades = _une_lista(
            lista_sem_numeros(payload.get("fragilidades"), permitidos),
            base.fragilidades,
        )
        base.invalidadores = _une_lista(
            lista_sem_numeros(payload.get("invalidadores"), permitidos),
            base.invalidadores,
        )
        base.avisos_legais = _une_lista(
            lista_sem_numeros(payload.get("avisos_legais"), permitidos),
            base.avisos_legais,
        )
        base.conclusao = sem_numeros_inventados(
            str(payload.get("conclusao", "") or "").strip(), permitidos
        )
        base.llm_aplicado = True
        base.linhas = [
            f"{r.nivel.upper()}: {r.tipo} — {r.descricao}" for r in base.riscos
        ]
        if base.conclusao:
            base.linhas.append(f"Conclusão do RED TEAM: {base.conclusao}")
        base.linhas.append(
            "O RED TEAM só avisa: nenhum achado bloqueia a análise nem o veredito."
        )
        return base


def _riscos_do_llm(bruto: Any, permitidos: set[str]) -> list[RiscoRedTeam]:
    """Normaliza os riscos que vieram do LLM, sem número inventado."""

    if not isinstance(bruto, list):
        return []
    achados: list[RiscoRedTeam] = []
    for item in bruto:
        if not isinstance(item, dict):
            continue
        tipo = str(item.get("tipo", "") or "").strip()
        descricao = sem_numeros_inventados(
            str(item.get("descricao", "") or "").strip(), permitidos
        )
        if not tipo or not descricao:
            continue
        nivel = str(item.get("nivel", "") or "").strip().lower()
        achados.append(RiscoRedTeam(
            tipo=tipo,
            nivel=nivel if nivel in _NIVEIS else NIVEL_MEDIO,
            descricao=descricao,
            o_que_verificar=sem_numeros_inventados(
                str(item.get("o_que_verificar", "") or "").strip(), permitidos
            ),
        ))
    return achados


def _une_riscos(primeira: list[RiscoRedTeam], segunda: list[RiscoRedTeam]) -> list[RiscoRedTeam]:
    """Une sem repetir o mesmo tipo+nível."""

    vista: set[tuple[str, str]] = set()
    saida: list[RiscoRedTeam] = []
    for risco in [*primeira, *segunda]:
        chave = (risco.tipo.lower(), risco.nivel)
        if chave in vista:
            continue
        vista.add(chave)
        saida.append(risco)
    return saida


def _une_lista(primeira: list[str], segunda: list[str]) -> list[str]:
    vista: set[str] = set()
    saida: list[str] = []
    for item in [*primeira, *segunda]:
        limpo = item.strip()
        if limpo and limpo not in vista:
            vista.add(limpo)
            saida.append(limpo)
    return saida


__all__ = ["RiscoRedTeam", "RedTeam", "ResultadoRedTeam"]
