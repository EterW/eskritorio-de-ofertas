"""VEREDITO do agente NSI: nota 0 a 100, classe e justificativa curta.

A nota soma cinco fatores com pesos de ``config/estimativas.yaml``:

    sinal_escala + margem_ticket + risco + facilidade_replicar + saturacao

Regras:

- a nota vai de 0 a 100 e a justificativa tem no máximo 5 linhas;
- cada fator que não tem dado fica ``indisponivel`` — ele não pontua, e a
  falta de dados é registrada;
- se a quantidade de dado real for menor que o corte configurado, a classe é
  ``DADOS INSUFICIENTES``, mesmo com nota alta;
- o Revisor de Risco (nível 3) só avisa: nunca bloqueia o veredito, ele
  desconta pontos e explica por quê.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from ..ia.nsi_schema import (
    ORIGEM_ESTIMADO,
    ORIGEM_INFORMADO,
    ORIGEM_MEDIDO,
    Metrica,
    Medidor,
)
from .nsi_estimador import (
    ConfigEstimativas,
    ResultadoEstimador,
    carregar_config_estimativas,
)

logger = logging.getLogger(__name__)

CLASSE_VALE_TESTAR = "VALE TESTAR"
CLASSE_TESTAR_COM_CAUTELA = "TESTAR COM CAUTELA"
CLASSE_NAO_VALE = "NÃO VALE"
CLASSE_DADOS_INSUFICIENTES = "DADOS INSUFICIENTES"

# Quantos pesos precisam ter dado real para a nota valer.
CORTES_PONTOS_DADOS = 25


@dataclass(slots=True)
class Risco:
    """Um achado do Revisor de Risco. Avisa, não bloqueia."""

    tipo: str
    nivel: str          # alto | medio | baixo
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
class RevisaoRisco:
    """Resultado da revisão de risco (nível 3)."""

    riscos: list[Risco] = field(default_factory=list)
    linhas: list[str] = field(default_factory=list)
    penalidade: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "riscos": [r.to_dict() for r in self.riscos],
            "linhas": list(self.linhas),
            "penalidade": round(self.penalidade, 2),
        }


@dataclass(slots=True)
class Veredito:
    """Veredito final: nota, classe, fatores e justificativa."""

    nota: int
    classe: str
    justificativa: list[str] = field(default_factory=list)
    fatores: dict[str, dict[str, Any]] = field(default_factory=dict)
    revisao_risco: RevisaoRisco | None = None
    linhas: list[str] = field(default_factory=list)

    @property
    def vale_testar(self) -> bool:
        return self.classe in (CLASSE_VALE_TESTAR, CLASSE_TESTAR_COM_CAUTELA)

    def to_dict(self) -> dict[str, Any]:
        return {
            "nota": self.nota,
            "classe": self.classe,
            "justificativa": list(self.justificativa),
            "fatores": dict(self.fatores),
            "revisao_risco": self.revisao_risco.to_dict() if self.revisao_risco else None,
            "linhas": list(self.linhas),
        }


class RevisorRisco:
    """Agente crítico de nível 3: aponta risco, não bloqueia nada."""

    def __init__(self, config: ConfigEstimativas | None = None) -> None:
        self.config = config or carregar_config_estimativas()
        self.medidor = Medidor()

    def revisar(
        self,
        ficha: Any,
        estimativa: ResultadoEstimador,
        *,
        sinais_escala: list[dict[str, str]] | None = None,
    ) -> RevisaoRisco:
        """Aplica os avisos de política/legal/saturação/oferta fraca."""

        revisao = RevisaoRisco()
        penalidades = self.config.secao("risco")
        sinais = sinais_escala or []

        # 1) Política de anúncios: a lista de avisos legais da página.
        avisos = list(getattr(ficha, "avisos_legais", []) or [])
        if avisos:
            revisao.riscos.append(Risco(
                tipo="política de anúncios",
                nivel="alto",
                descricao=f"A página traz {len(avisos)} aviso(s) que costumam barrar anúncio: "
                          f"{'; '.join(avisos[:3])}.",
                o_que_verificar="Leia a política atual da plataforma e ajuste a peça antes de subir.",
            ))
            revisao.penalidade += float(penalidades.get("penalidade_politica", 20))

        # 2) Risco legal a verificar (CDC, ANVISA, CONAR).
        legal: list[str] = []
        nome = getattr(ficha, "nome", None)
        texto = " ".join(
            [str(getattr(nome, "valor", "") or "")]
            + [str(item) for item in avisos]
            + [str(item.get("descricao", "")) for item in sinais]
        ).lower()
        if any(marca in texto for marca in ("remédio", "medicament", "tratamento", "cura", "emagre")):
            legal.append("ANVISA: oferta de saúde exige registro e carece de revisão jurídica.")
        if any(marca in texto for marca in ("garantia", "reembolso", "devolução", "dias")):
            legal.append("CDC: direito de arrependimento e regras de reembolso precisam ser claros.")
        if any(marca in texto for marca in ("depoimento", "aluno", "cliente", "prova social")):
            legal.append("CONAR: prova social e depoimento precisam de autorização e contexto.")
        if legal:
            revisao.riscos.append(Risco(
                tipo="risco legal a verificar",
                nivel="medio",
                descricao=" ".join(legal),
                o_que_verificar="Não é aconselhamento jurídico: confirme com quem entende do assunto.",
            ))
            revisao.penalidade += float(penalidades.get("penalidade_legal", 15))

        # 3) Oferta fraca: sem preço, sem prova social, sem urgência.
        preco = getattr(ficha, "preco", None)
        tem_preco = bool(preco and preco.disponivel)
        tem_prova = bool(getattr(ficha, "prova_social", None) and ficha.prova_social.disponivel)
        tem_urgencia = bool(getattr(ficha, "urgencia", None) and ficha.urgencia.disponivel)
        if not tem_preco:
            revisao.riscos.append(Risco(
                tipo="oferta fraca",
                nivel="alto",
                descricao="Nenhum preço visível no HTML: não dá para calcular margem nem orçamento.",
                o_que_verificar="Confirme o preço na página ou peça ao dono para informar.",
            ))
            revisao.penalidade += float(penalidades.get("penalidade_oferta_fraca", 15))
        elif not tem_prova and not tem_urgencia:
            revisao.riscos.append(Risco(
                tipo="oferta fraca",
                nivel="medio",
                descricao="Sem prova social e sem urgência no texto: o gancho precisa de mais trabalho.",
                o_que_verificar="Peça depoimentos autorizados ou defina um prazo real.",
            ))
            revisao.penalidade += float(penalidades.get("penalidade_oferta_fraca", 15)) / 2

        # 4) Saturação: muitos sinais de escala ao mesmo tempo.
        if len(sinais) >= 4:
            revisao.riscos.append(Risco(
                tipo="saturação",
                nivel="medio",
                descricao=f"{len(sinais)} sinais de escala ao mesmo tempo: o nicho pode estar concorrido.",
                o_que_verificar="Check de concorrência antes de escalar o orçamento.",
            ))
            revisao.penalidade += float(penalidades.get("penalidade_saturacao", 10))

        revisao.linhas = [
            f"{r.nivel.upper()}: {r.tipo} — {r.descricao}" for r in revisao.riscos
        ]
        if not revisao.riscos:
            revisao.linhas.append("Nenhum risco objetivo encontrado nos dados coletados.")
        revisao.linhas.append(
            "O Revisor de Risco só avisa: nenhum achado bloqueia a análise."
        )
        return revisao


class VeredictadorNSI:
    """Calcula a nota 0-100 e a classe do veredito."""

    def __init__(self, config: ConfigEstimativas | None = None) -> None:
        self.config = config or carregar_config_estimativas()
        self.medidor = Medidor()
        self.revisor = RevisorRisco(self.config)

    def _fator_sinal_escala(self, sinais: list[dict[str, str]]) -> tuple[float, Metrica, str]:
        """Sinal de escala: mais sinais confirmados, mais pontos (máx. 100)."""

        if not sinais:
            return 0.0, self.medidor.indisponivel(fonte="coleta", nota="nenhum sinal de escala"), ""
        pontos = min(100.0, len(sinais) / 5.0 * 100.0)
        metrica = self.medidor.medido(
            len(sinais), fonte="sinais na página", nota=f"{len(sinais)} sinal(is) de escala"
        )
        return pontos, metrica, f"{len(sinais)} sinal(is) de escala na página"

    def _fator_margem(self, estimativa: ResultadoEstimador) -> tuple[float, Metrica, str]:
        """Margem/ticket: acima de R$ 30 de margem por venda já é 100."""

        margem = estimativa.margem_por_venda
        if not margem.disponivel:
            return 0.0, margem, ""
        pontos = max(0.0, min(100.0, (margem.numero or 0.0) / 30.0 * 100.0))
        return pontos, margem, f"margem por venda de R$ {margem.numero:.2f}"

    def _fator_facilidade(self, ficha: Any) -> tuple[float, Metrica, str]:
        """Facilidade de replicar: stack simples e checkout conhecido."""

        stack = list(getattr(ficha, "stack", []) or [])
        checkout = str(getattr(ficha, "checkout", "") or "")
        if not stack and not checkout:
            return 0.0, self.medidor.indisponivel(fonte="coleta", nota="stack desconhecida"), ""
        pontos = min(100.0, 30.0 + len(stack) * 12.0 + (22.0 if checkout else 0.0))
        return pontos, self.medidor.medido(
            len(stack), fonte="stack detectada", nota=", ".join(stack[:4]) or checkout
        ), f"stack: {', '.join(stack[:4]) or checkout or 'não identificada'}"

    def _fator_saturacao(self, sinais: list[dict[str, str]]) -> tuple[float, Metrica, str]:
        """Saturação: muitos sinais ao mesmo tempo é mau (fator inverso).

        Sem sinal nenhum, a saturação é desconhecida: o fator fica em 50
        (neutro), mas a métrica é ``indisponivel``, então o fator não conta
        como dado e a justificativa diz que falta dado.
        """

        if not sinais:
            return 50.0, self.medidor.indisponivel(fonte="coleta", nota="sinal ausente"), ""
        pontos = max(0.0, 100.0 - (len(sinais) - 1) * 15.0)
        return pontos, self.medidor.medido(
            len(sinais), fonte="sinais na página", nota="mais sinais = mais concorrência"
        ), f"{len(sinais)} sinal(is) podem indicar saturação"

    def vereditar(
        self,
        ficha: Any,
        estimativa: ResultadoEstimador,
        *,
        sinais_escala: list[dict[str, str]] | None = None,
        com_risco: bool = True,
    ) -> Veredito:
        """Calcula nota, classe e justificativa (máx. 5 linhas)."""

        sinais = sinais_escala if sinais_escala is not None else list(getattr(ficha, "sinais_escala", []) or [])
        pesos = self.config.pesos_veredito()

        revisao = self.revisor.revisar(ficha, estimativa, sinais_escala=sinais) if com_risco else None
        penalidade = revisao.penalidade if revisao else 0.0
        # Sem revisão de risco o fator fica neutro (100): nada foi penalizado.
        fator_risco = max(0.0, 100.0 - penalidade * 4.0)

        fatores: dict[str, tuple[float, Metrica, str]] = {
            "sinal_escala": self._fator_sinal_escala(sinais),
            "margem_ticket": self._fator_margem(estimativa),
            "risco": (
                fator_risco,
                self.medidor.estimado(
                    round(fator_risco, 2),
                    fonte="Revisor de Risco" if revisao else "sem revisão de risco",
                ),
                f"penalidade de risco: {penalidade:.0f}" if revisao else "",
            ),
            "facilidade_replicar": self._fator_facilidade(ficha),
            "saturacao": self._fator_saturacao(sinais),
        }

        pontos_dados = 0.0
        pontos_total = 0.0
        fatores_dict: dict[str, dict[str, Any]] = {}
        justificativa: list[str] = []

        for chave, (fator, metrica, resumo) in fatores.items():
            peso = pesos.get(chave, 0.0)
            contrib = fator * peso / 100.0
            pontos_total += contrib
            if metrica.origem in (ORIGEM_MEDIDO, ORIGEM_INFORMADO):
                pontos_dados += peso
            elif metrica.origem == ORIGEM_ESTIMADO and chave in ("margem_ticket", "risco"):
                # Cálculo do agente sobre dado do dono/da página: conta como dado.
                pontos_dados += peso * 0.5
            fatores_dict[chave] = {
                "fator": round(fator, 2),
                "peso": round(peso, 2),
                "contribuicao": round(contrib, 2),
                "metrica": metrica.to_dict(),
                "resumo": resumo,
            }
            if resumo:
                justificativa.append(f"{chave}: {resumo}")

        nota = int(round(max(0.0, min(100.0, pontos_total))))

        # Classe: corte por nota e corte por volume de dado real.
        if pontos_dados < CORTES_PONTOS_DADOS:
            classe = CLASSE_DADOS_INSUFICIENTES
            justificativa.append(
                f"Dados insuficientes: só {pontos_dados:.0f} de {sum(pesos.values()):.0f} pontos "
                "têm dado real."
            )
        elif nota >= self.config.limiar_classe("vale_testar", 70):
            classe = CLASSE_VALE_TESTAR
        elif nota >= self.config.limiar_classe("teste_com_cautela", 45):
            classe = CLASSE_TESTAR_COM_CAUTELA
        else:
            classe = CLASSE_NAO_VALE

        justificativa = justificativa[:5]
        return Veredito(
            nota=nota,
            classe=classe,
            justificativa=justificativa,
            fatores=fatores_dict,
            revisao_risco=revisao,
            linhas=[f"nota {nota}/100 · {classe}"],
        )


# Reexporta o que o pipeline usa.
__all__ = [
    "CLASSE_DADOS_INSUFICIENTES",
    "CLASSE_NAO_VALE",
    "CLASSE_TESTAR_COM_CAUTELA",
    "CLASSE_VALE_TESTAR",
    "RevisaoRisco",
    "RevisorRisco",
    "Risco",
    "VeredictadorNSI",
    "Veredito",
]
