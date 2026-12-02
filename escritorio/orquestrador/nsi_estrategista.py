"""ESTRATEGISTA do agente NSI: ângulo, funil, stack e plano de 7 dias.

O ESTRATEGISTA transforma a ficha da oferta em um plano executável. Ele
reaproveita o protocolo de teste de 7 dias que já existe no projeto
(escritorio/orquestrador/treasury.py: decisão no dia 2, no dia 4 e no dia 7,
com limite diário = pocket_cap / total_dias) e o ``pocket_cap`` do dono.

Regra da especificação: **cada tática carrega uma fonte pesquisada ou o
rótulo "hipótese"**. Como esta versão não tem ferramenta de busca web, toda
tática sai marcada como hipótese — nada de URL, estatística ou relatório
inventado.

Dois camadas:

1. **Determinística**: monta o esqueleto do plano (ângulo, estrutura, funil,
   stack, o dia a dia do protocolo de 7 dias, métricas de decisão e critério
   de parada) a partir dos fatos coletados. É o piso confiável.
2. **LLM local (Ollama)**: reescreve o plano com a estrutura da oferta.
   Sem Ollama, o esqueleto determinístico permanece.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any

from ..ia.nsi_schema import FichaOferta
from ..ia.prompts_nsi import ESQUEMA_ESTRATEGISTA, montar_prompt_estrategista
from .nsi_numeros import lista_sem_numeros, numeros_do_contexto, sem_numeros_inventados

logger = logging.getLogger(__name__)

# Rótulo obrigatório: sem busca web, toda tática é hipótese.
ROTULO_HIPOTESE = "hipótese"

# Protocolo do projeto: decisão no dia 2, no dia 4 e no dia 7.
DIAS_DE_DECISAO = (2, 4, 7)
TOTAL_DIAS = 7


@dataclass(slots=True)
class Tatica:
    """Uma tática do plano: sempre com a origem (link pesquisado ou hipótese)."""

    nome: str
    descricao: str
    fonte: str = ROTULO_HIPOTESE

    @property
    def e_hipotese(self) -> bool:
        return self.fonte.strip().lower() == ROTULO_HIPOTESE

    def formatado(self) -> str:
        return f"{self.nome}: {self.descricao} [{self.fonte}]"

    def to_dict(self) -> dict[str, Any]:
        return {
            "nome": self.nome,
            "descricao": self.descricao,
            "fonte": self.fonte,
            "hipotese": self.e_hipotese,
        }


@dataclass(slots=True)
class ResultadoEstrategista:
    """Plano do ESTRATEGISTA."""

    angulo: str = ""
    promessa: str = ""
    estrutura_oferta: list[str] = field(default_factory=list)
    funil: list[str] = field(default_factory=list)
    stack_sugerida: list[str] = field(default_factory=list)
    plano_7_dias: list[str] = field(default_factory=list)
    metricas_decisao: list[str] = field(default_factory=list)
    criterio_parada: list[str] = field(default_factory=list)
    taticas: list[Tatica] = field(default_factory=list)
    linhas: list[str] = field(default_factory=list)
    llm_aplicado: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "angulo": self.angulo,
            "promessa": self.promessa,
            "estrutura_oferta": list(self.estrutura_oferta),
            "funil": list(self.funil),
            "stack_sugerida": list(self.stack_sugerida),
            "plano_7_dias": list(self.plano_7_dias),
            "metricas_decisao": list(self.metricas_decisao),
            "criterio_parada": list(self.criterio_parada),
            "taticas": [t.to_dict() for t in self.taticas],
            "linhas": list(self.linhas),
            "llm_aplicado": self.llm_aplicado,
        }

    def para_relatorio(self) -> list[str]:
        """O plano em linhas, na ordem em que entra na seção 8 do relatório."""

        linhas: list[str] = []
        if self.angulo:
            linhas.append(f"Ângulo: {self.angulo}")
        if self.promessa:
            linhas.append(f"Promessa: {self.promessa}")
        if self.estrutura_oferta:
            linhas.append("Estrutura da oferta: " + " · ".join(self.estrutura_oferta))
        if self.funil:
            linhas.append("Funil: " + " · ".join(self.funil))
        if self.stack_sugerida:
            linhas.append("Stack sugerida: " + " · ".join(self.stack_sugerida))
        if self.plano_7_dias:
            linhas.append("")
            linhas.append("Plano de 7 dias:")
            linhas.extend(f"- {linha}" for linha in self.plano_7_dias)
        if self.metricas_decisao:
            linhas.append("")
            linhas.append("Métricas de decisão:")
            linhas.extend(f"- {linha}" for linha in self.metricas_decisao)
        if self.criterio_parada:
            linhas.append("")
            linhas.append("Critério de parada:")
            linhas.extend(f"- {linha}" for linha in self.criterio_parada)
        if self.taticas:
            linhas.append("")
            linhas.append("Táticas (com a origem de cada uma):")
            linhas.extend(f"- {tatica.formatado()}" for tatica in self.taticas)
        return linhas


class Estrategista:
    """Monta o plano de replicação da oferta."""

    def __init__(self, client: Any | None = None, model: str = "qwen3:4b-instruct") -> None:
        self.client = client
        self.model = model

    # ------------------------------------------------------------- determinístico

    def _angulo(self, ficha: FichaOferta) -> str:
        """Ângulo de entrada: sai da dor/objeção que a página mostra."""

        if ficha.prova_social.disponivel:
            return (
                f"Prova social como porta de entrada: "
                f"{ficha.prova_social.valor} sustained pela garantia da oferta."
            )
        if ficha.urgencia.disponivel:
            return f"Prazo como entrada: {ficha.urgencia.valor}."
        if ficha.garantia.disponivel:
            return f"Risco zero como entrada: {ficha.garantia.valor}."
        return (
            "Ângulo indisponível: a página não expõe prova social, urgência nem garantia "
            "no HTML — defina a dor e a promessa antes de anunciar."
        )

    def _promessa(self, ficha: FichaOferta) -> str:
        """Promessa central, sem promessa de ganho garantido."""

        partes: list[str] = []
        if ficha.nome.disponivel:
            partes.append(f"Entregar {ficha.nome.valor}")
        if ficha.preco.disponivel:
            partes.append(f"por {ficha.preco.formatado(prefixo='R$ ')}")
        if ficha.garantia.disponivel:
            partes.append(f"com {ficha.garantia.valor}")
        if not partes:
            return (
                "Promessa indisponível: nome, preço e garantia não estão no HTML da página."
            )
        return (
            " ".join(partes)
            + ". Sem promessa de ganho garantido: o anúncio mostra o produto, o preço e "
            "a garantia, e deixa o resultado para o announcement decidir."
        )

    def _estrutura(self, ficha: FichaOferta) -> list[str]:
        """Os blocos da oferta, na ordem do funil de venda."""

        estrutura = [
            "Dor: nomeie o problema que o público já sente (sem dado de pesquisa — "
            "escreva a dor em uma frase e teste).",
            "Promessa: " + self._promessa(ficha),
        ]
        if ficha.prova_social.disponivel:
            estrutura.append(f"Prova: {ficha.prova_social.valor}.")
        else:
            estrutura.append("Prova: indisponível no HTML — junte depoimento autorizado do dono.")
        if ficha.garantia.disponivel:
            estrutura.append(f"Objeção de risco: {ficha.garantia.valor}.")
        else:
            estrutura.append("Objeção de risco: sem garantia visível — trate a objeção no criativo.")
        if ficha.preco_original.disponivel and ficha.preco.disponivel:
            estrutura.append(
                f"Oferta: {ficha.preco.formatado(prefixo='R$ ')} "
                f"(de {ficha.preco_original.formatado(prefixo='R$ ')})."
            )
        elif ficha.preco.disponivel:
            estrutura.append(f"Oferta: {ficha.preco.formatado(prefixo='R$ ')}.")
        else:
            estrutura.append("Oferta: preço indisponível no HTML.")
        if ficha.urgencia.disponivel:
            estrutura.append(f"Urgência: {ficha.urgencia.valor}.")
        else:
            estrutura.append("Urgência: indisponível — defina um prazo real antes de subir.")
        estrutura.append("CTA: uma ação só (comprar agora ou falar comigo), sem link de terceiro.")
        return estrutura

    def _funil(self, ficha: FichaOferta) -> list[str]:
        """O caminho até a compra e o que medir em cada etapa."""

        funil = [
            "Tráfego pago → página de oferta (o que já existe): medir impressões e cliques.",
            "Página de oferta → clique no CTA: medir o clique no botão de compra.",
            "CTA → checkout: medir início de checkout.",
            "Checkout → compra: medir conversão e o motivo de abandono, se a plataforma devolver.",
        ]
        if ficha.links_funil:
            tipos = ", ".join(sorted({link.get("tipo", "") for link in ficha.links_funil if link.get("tipo")}))
            funil.append(
                f"Links de funil observados na página: {tipos} — siga esses endereços para "
                "mapear o caminho completo."
            )
        else:
            funil.append(
                "Links de funil: indisponível no HTML — abra a página logado e mapeie "
                "carrinho, checkout e página de obrigado."
            )
        funil.append(
            "Sem analytics ou pixel confirmado, as métricas do funil ficam indisponíveis: "
            "confirme o evento de conversão antes de rodar."
        )
        return funil

    def _stack(self, ficha: FichaOferta) -> list[str]:
        """Stack sugerida: a detectada na página, mais o que falta."""

        stack: list[str] = []
        for item in ficha.stack[:5]:
            stack.append(f"{item} (detectado na página)")
        if not stack:
            stack.append(
                "Plataforma de checkout: indisponível — descubra em qual plataforma a "
                "página de compra roda antes de escolher o resto."
            )
        if not ficha.pixels:
            stack.append(
                "Rastreamento: nenhum pixel encontrado no HTML — instale o pixel de "
                "conversão da plataforma ou um container GTM antes do teste."
            )
        stack.append(
            "Anúncio: Meta Ads ou Google Ads — escolha uma só plataforma no teste de 7 dias "
            "para não misturar o aprendizado."
        )
        stack.append(
            "Material: gravação vertical de 30 a 60s + legenda curta, produzidos por você "
            "(material original, sem reuso de peça de terceiro)."
        )
        return stack

    def _plano_7_dias(
        self,
        ficha: FichaOferta,
        *,
        cpa_alvo: str = "indisponível",
        orcamento: str = "indisponível",
        pocket_cap: float = 150.0,
    ) -> list[str]:
        """O dia a dia no protocolo de 7 dias do projeto."""

        limite_diario = pocket_cap / TOTAL_DIAS
        plano = [
            "Dia 1 — montar: página própria com copy original, pixel de conversão "
            "disparando e 3 criativos prontos. Gasto do dia: R$ 0.",
            f"Dia 1 e 2 — subir os 3 criativos com o orçamento de {orcamento} e o "
            f"limite diário de R$ {limite_diario:.2f} (cota do bolso dividida por {TOTAL_DIAS}).",
            f"Dia 2 — primeira decisão: CPA alvo {cpa_alvo}. Se o CPA já passou de 1,5x "
            "o CPA alvo com pelo menos uma venda, pause o criativo e reescreva o gancho.",
            "Dia 3 e 4 — manter só o criativo com melhor sinal; subir +20% no "
            "orçamento do vencedor e testar um gancho novo no mesmo ângulo.",
            "Dia 4 — segunda decisão: se o criativo novo não bateu o CPA alvo, volte ao "
            "gancho anterior; se ninguém comprou ainda, o problema está na oferta ou na "
            "página, não no anúncio.",
            "Dia 5 e 6 — deixar o vencedor rodar até acumular 3x o CPA alvo em gasto "
            "antes de decidir de novo.",
            "Dia 7 — decisão final: escalar o vencedor em degraus de +20%, ou descartar "
            "a oferta e registrar o motivo no relatório.",
        ]
        return plano

    def _metricas_decisao(self, ficha: FichaOferta, *, cpa_alvo: str = "indisponível") -> list[str]:
        """Métricas que definem continuar, ajustar ou parar."""

        return [
            f"CPA real (gasto ÷ vendas): meta {cpa_alvo}. É o número que decide.",
            "CTR do criativo: se estiver muito abaixo da premissa, o problema é o gancho.",
            "Conversão clique → compra: se está alta e o CPA alto, o problema é o custo do clique.",
            "Taxa de início de checkout: se cai muito, a oferta ou o preço não segura.",
            "Vendas acumuladas: decide quando o dado vale (protocolo: 3x o CPA alvo em gasto).",
        ]

    def _criterio_parada(self, *, orcamento: str = "indisponível", pocket_cap: float = 150.0) -> list[str]:
        """O que faz o teste parar antes de perder dinheiro."""

        return [
            f"Gasto total reaching {orcamento} sem venda: parar. O teste acabou.",
            f"Cota do bolso (R$ {pocket_cap:.2f}) atingida: parar de gastar, sem exceção.",
            "Anúncio reprovado pela plataforma: parar e corrigir a peça antes de reenviar.",
            "Pixel de conversão não disparando: parar — sem evento não há CPA medido.",
            "Duas trocas de gancho sem venda no dia 4: parar e revisar oferta, não criativo.",
        ]

    # ------------------------------------------------------------- análise

    def planejar(
        self,
        ficha: FichaOferta,
        *,
        cpa_alvo: str = "indisponível",
        orcamento: str = "indisponível",
        pocket_cap: float = 150.0,
        observacoes: str = "",
    ) -> ResultadoEstrategista:
        """Plano determinístico. É o piso do que o ESTRATEGISTA entrega."""

        taticas = [
            Tatica(
                nome="Reescrever a página",
                descricao=(
                    "mesma estrutura e mesmo ângulo da oferta analisada, com copy, headlines "
                    "e criativo próprios"
                ),
                fonte=ROTULO_HIPOTESE,
            ),
            Tatica(
                nome="Rodar 3 criativos no mesmo ângulo",
                descricao="mesmo ângulo, três ganchos distintos, um único criativo vencedor por dia",
                fonte=ROTULO_HIPOTESE,
            ),
            Tatica(
                nome="Testar uma plataforma só",
                descricao="Meta Ads ou Google Ads no teste de 7 dias, para não misturar aprendizado",
                fonte=ROTULO_HIPOTESE,
            ),
            Tatica(
                nome="Instrumentar antes de anunciar",
                descricao="pixel de conversão + UTM em todos os links + evento de compra testado",
                fonte=ROTULO_HIPOTESE,
            ),
        ]

        resultado = ResultadoEstrategista(
            angulo=self._angulo(ficha),
            promessa=self._promessa(ficha),
            estrutura_oferta=self._estrutura(ficha),
            funil=self._funil(ficha),
            stack_sugerida=self._stack(ficha),
            plano_7_dias=self._plano_7_dias(
                ficha, cpa_alvo=cpa_alvo, orcamento=orcamento, pocket_cap=pocket_cap
            ),
            metricas_decisao=self._metricas_decisao(ficha, cpa_alvo=cpa_alvo),
            criterio_parada=self._criterio_parada(orcamento=orcamento, pocket_cap=pocket_cap),
            taticas=taticas,
        )
        resultado.linhas = resultado.para_relatorio()
        return resultado

    async def planejar_com_llm(
        self,
        ficha: FichaOferta,
        *,
        cpa_alvo: str = "indisponível",
        orcamento: str = "indisponível",
        pocket_cap: float = 150.0,
        veredito_classe: str = "indisponível",
        veredito_nota: str = "indisponível",
        observacoes: str = "",
    ) -> ResultadoEstrategista:
        """Plano com o LLM local. Sem Ollama, devolve o esqueleto determinístico."""

        base = self.planejar(
            ficha,
            cpa_alvo=cpa_alvo,
            orcamento=orcamento,
            pocket_cap=pocket_cap,
            observacoes=observacoes,
        )
        if self.client is None:
            base.linhas.append(
                "Plano montado só pela camada determinística "
                "(cliente Ollama não configurado nesta execução)."
            )
            return base

        prompt = montar_prompt_estrategista(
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
            links_funil=list(ficha.links_funil),
            veredito_classe=veredito_classe,
            veredito_nota=veredito_nota,
            cpa_alvo=cpa_alvo,
            orcamento=orcamento,
            observacoes=observacoes,
        )

        try:
            payload = await self.client.chat_json_livre(
                self.model,
                [{"role": "system", "content": prompt}],
                json_schema=ESQUEMA_ESTRATEGISTA,
            )
        except Exception as exc:
            logger.warning("ESTRATEGISTA: Ollama indisponível (%s). Mantido o determinístico.", exc)
            base.linhas.append(
                f"Plano do LLM indisponível ({exc}); vale o esqueleto determinístico."
            )
            return base

        # Números permitidos: só os que estão no contexto que foi dado ao LLM.
        permitidos = numeros_do_contexto(
            ficha.preco.formatado(),
            ficha.preco_original.formatado(),
            ficha.comissao.formatado(),
            cpa_alvo,
            orcamento,
            veredito_nota,
            str(pocket_cap),
            str(TOTAL_DIAS),
        )

        base.angulo = sem_numeros_inventados(
            str(payload.get("angulo", "") or "").strip(), permitidos
        ) or base.angulo
        base.promessa = sem_numeros_inventados(
            str(payload.get("promessa", "") or "").strip(), permitidos
        ) or base.promessa
        base.estrutura_oferta = _lista_sem_numeros(payload.get("estrutura_oferta"), permitidos) or base.estrutura_oferta
        base.funil = _lista_sem_numeros(payload.get("funil"), permitidos) or base.funil
        base.stack_sugerida = _lista_sem_numeros(payload.get("stack_sugerida"), permitidos) or base.stack_sugerida
        base.plano_7_dias = _lista_sem_numeros(payload.get("plano_7_dias"), permitidos) or base.plano_7_dias
        base.metricas_decisao = _lista_sem_numeros(payload.get("metricas_decisao"), permitidos) or base.metricas_decisao
        base.criterio_parada = _lista_sem_numeros(payload.get("criterio_parada"), permitidos) or base.criterio_parada

        hipoteses = _lista_sem_numeros(payload.get("hipoteses"), permitidos)
        for item in hipoteses:
            base.taticas.append(Tatica(
                nome="Tática do plano",
                descricao=_sem_rotulo_duplicado(item),
                fonte=ROTULO_HIPOTESE,
            ))

        base.llm_aplicado = True
        base.linhas = base.para_relatorio()
        base.linhas.append(
            "Sem ferramenta de busca web nesta versão, todas as táticas acima são hipóteses "
            "e precisam de validação com dado real do Gerenciador de Anúncios."
        )
        return base


def _lista(bruto: Any) -> list[str]:
    if not isinstance(bruto, list):
        return []
    return [str(item).strip() for item in bruto if str(item).strip()]


def _sem_rotulo_duplicado(texto: str) -> str:
    """Tira o rótulo de hipótese que o LLM às vezes escreve no fim da frase.

    ``Tatica.formatado`` já coloca o rótulo uma vez. Sem esta limpeza, a
    linha sai como "traz X [hipótese] [hipótese]".
    """

    limpo = re.sub(
        rf"\s*\[{ROTULO_HIPOTESE}\]\s*$",
        "",
        texto or "",
        flags=re.IGNORECASE,
    )
    return limpo.strip() or (texto or "").strip()


def _lista_sem_numeros(bruto: Any, permitidos: set[str]) -> list[str]:
    """Lista de strings com os números não verificados removidos."""

    return lista_sem_numeros(bruto, permitidos)


__all__ = ["DIAS_DE_DECISAO", "Estrategista", "ResultadoEstrategista", "ROTULO_HIPOTESE", "Tatica"]
