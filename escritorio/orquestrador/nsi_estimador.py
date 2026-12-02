"""ESTIMADOR e ORÇAMENTO do agente NSI.

As fórmulas são as da especificação (docs/agente_nsi_ofertas.md, seção
"ORÇAMENTO DE TRÁFEGO"), com as premissas vindas de ``config/estimativas.yaml``:

    margem_por_venda = ticket x (1 - taxas - reembolso) - custo_produto - frete
    CPA_equilibrio   = margem_por_venda
    ROAS_equilibrio  = ticket / CPA_equilibrio
    CPA_alvo         = CPA_equilibrio x (1 - lucro_desejado)
    gasto_por_criativo_ate_decidir = k x CPA_alvo
    orcamento_teste  = n_criativos x gasto_por_criativo_ate_decidir

Regra dura: toda premissa é ``estimado``. O que o dono informou é
``informado_pelo_dono``. O que veio da página é ``medido``. Sem dado, é
``indisponivel`` — nunca zero.

O projeto não tem dependência de YAML, então este módulo traz um parser
mínimo e estrito do subconjunto usado pelo arquivo (mapas aninhados de
scalares). Formato fora do subconjunto é erro explícito.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..ia.nsi_schema import ORIGEM_ESTIMADO, ORIGEM_INFORMADO, Metrica, Medidor

logger = logging.getLogger(__name__)

CAMINHO_CONFIG_PADRAO = Path(__file__).resolve().parents[2] / "config" / "estimativas.yaml"


class ErroConfigEstimativas(ValueError):
    """Config de estimativas ausente, ilegível ou fora do formato aceito."""


# ===================================================================== config

def _sem_comentario(linha: str) -> str:
    resultado: list[str] = []
    aspas: str | None = None
    for indice, caractere in enumerate(linha):
        if aspas is None and caractere in ("'", '"'):
            aspas = caractere
            resultado.append(caractere)
            continue
        if aspas is not None and caractere == aspas:
            aspas = None
            resultado.append(caractere)
            continue
        if aspas is None and caractere == "#":
            if indice == 0 or linha[indice - 1] in (" ", "\t"):
                break
            resultado.append(caractere)
            continue
        resultado.append(caractere)
    return "".join(resultado).rstrip()


def _escalar(valor: str, numero: int) -> Any:
    texto = valor.strip()
    if texto.startswith('"') and texto.endswith('"') and len(texto) >= 2:
        return texto[1:-1]
    if texto.startswith("'") and texto.endswith("'") and len(texto) >= 2:
        return texto[1:-1].replace("''", "'")
    if texto.startswith("[") or texto.startswith("{") or texto.startswith("&") or texto.startswith("*"):
        raise ErroConfigEstimativas(f"Linha {numero}: valor {texto!r} fora do subconjunto suportado.")
    try:
        return int(texto)
    except ValueError:
        pass
    try:
        return float(texto)
    except ValueError:
        pass
    if texto.lower() in ("true", "false"):
        return texto.lower() == "true"
    return texto


def parse_estimativas_yaml(texto: str) -> dict[str, Any]:
    """Lê o subconjunto de YAML usado por ``config/estimativas.yaml``.

    Aceita: mapas de topo com escalares, mapas aninhados (um nível) e
    escalares soltos no topo. Tudo fora disso é erro explícito — nunca um
    palpite silencioso.
    """

    dados: dict[str, Any] = {}
    chave_atual: str | None = None

    for numero, linha_bruta in enumerate(texto.splitlines(), start=1):
        if "\t" in linha_bruta:
            raise ErroConfigEstimativas(f"Linha {numero}: tabulação não é permitida no YAML.")

        linha = _sem_comentario(linha_bruta)
        if not linha.strip():
            continue

        indentacao = len(linha) - len(linha.lstrip(" "))
        conteudo = linha.strip()

        if indentacao == 0:
            if conteudo.endswith(":"):
                chave_atual = conteudo[:-1].strip()
                if not chave_atual:
                    raise ErroConfigEstimativas(f"Linha {numero}: chave vazia.")
                if chave_atual in dados:
                    raise ErroConfigEstimativas(f"Linha {numero}: chave duplicada {chave_atual!r}.")
                dados[chave_atual] = {}
                continue

            # Escalar no topo: "ctr: 0.01"
            if ":" not in conteudo:
                raise ErroConfigEstimativas(
                    f"Linha {numero}: esperado 'chave:' no topo, veio {conteudo!r}."
                )
            chave, _, valor = conteudo.partition(":")
            chave = chave.strip()
            if not chave:
                raise ErroConfigEstimativas(f"Linha {numero}: propriedade sem nome.")
            if chave in dados:
                raise ErroConfigEstimativas(f"Linha {numero}: chave duplicada {chave!r}.")
            dados[chave] = _escalar(valor, numero)
            chave_atual = None
            continue

        if indentacao != 2:
            raise ErroConfigEstimativas(
                f"Linha {numero}: indentação inesperada ({indentacao} espaços); use 2."
            )
        if chave_atual is None:
            raise ErroConfigEstimativas(f"Linha {numero}: propriedade sem chave de topo.")
        if not isinstance(dados.get(chave_atual), dict):
            raise ErroConfigEstimativas(
                f"Linha {numero}: {chave_atual!r} é escalar e não aceita sub-propriedades."
            )
        if ":" not in conteudo:
            raise ErroConfigEstimativas(f"Linha {numero}: esperado 'chave: valor', veio {conteudo!r}.")

        chave, _, valor = conteudo.partition(":")
        chave = chave.strip()
        if not chave:
            raise ErroConfigEstimativas(f"Linha {numero}: propriedade sem nome.")
        dados[chave_atual][chave] = _escalar(valor, numero)

    if not dados:
        raise ErroConfigEstimativas("Config de estimativas vazia.")
    return dados


@dataclass(frozen=True, slots=True)
class ConfigEstimativas:
    """Premissas carregadas do YAML, já validadas."""

    dados: dict[str, Any]
    caminho: Path | None = None

    def secao(self, nome: str) -> dict[str, Any]:
        valor = self.dados.get(nome)
        if not isinstance(valor, dict):
            return {}
        return valor

    def numero(self, secao: str, chave: str, padrao: float) -> float:
        valor = self.secao(secao).get(chave, padrao)
        try:
            return float(valor)
        except (TypeError, ValueError):
            return float(padrao)

    @property
    def taxas(self) -> float:
        return self.numero("margem", "taxas", 0.08)

    @property
    def reembolso(self) -> float:
        return self.numero("margem", "reembolso", 0.05)

    @property
    def custo_produto(self) -> float:
        return self.numero("margem", "custo_produto", 0.0)

    @property
    def frete(self) -> float:
        return self.numero("margem", "frete", 0.0)

    @property
    def lucro_desejado(self) -> float:
        return self.numero("margem", "lucro_desejado", 0.3)

    @property
    def ctr(self) -> float:
        return self.numero("trafego", "ctr", self.numero("", "ctr", 0.01))

    @property
    def cvr(self) -> float:
        return self.numero("trafego", "cvr", self.numero("", "cvr", 0.02))

    @property
    def cpm(self) -> float:
        return self.numero("trafego", "cpm", self.numero("", "cpm", 20.0))

    @property
    def n_criativos(self) -> int:
        return int(self.numero("orcamento", "n_criativos", 3))

    @property
    def k_cpa(self) -> float:
        return self.numero("orcamento", "k_cpa", 2.5)

    @property
    def faixa_minima(self) -> float:
        return self.numero("orcamento", "faixa_minima", 50.0)

    @property
    def faixa_recomendada(self) -> float:
        return self.numero("orcamento", "faixa_recomendada", 150.0)

    @property
    def teto_pocket_cap(self) -> float:
        return self.numero("orcamento", "teto_pocket_cap", 150.0)

    def pesos_veredito(self) -> dict[str, float]:
        """Pesos do veredito, normalizados para somar 100.

        O config traz os pesos como inteiros que somam 100. Se o dono editar
        o arquivo e a soma mudar, os pesos são reescaleados para 100 — assim
        a nota continua sendo 0 a 100 e nenhum fator some da conta.
        """

        brutos = {
            "sinal_escala": self.numero("veredito", "sinal_escala", 25),
            "margem_ticket": self.numero("veredito", "margem_ticket", 25),
            "risco": self.numero("veredito", "risco", 20),
            "facilidade_replicar": self.numero("veredito", "facilidade_replicar", 15),
            "saturacao": self.numero("veredito", "saturacao", 15),
        }
        total = sum(brutos.values()) or 1.0
        return {chave: valor / total * 100.0 for chave, valor in brutos.items()}

    def limiar_classe(self, nome: str, padrao: float) -> float:
        return self.numero("classes", nome, padrao)


def carregar_config_estimativas(caminho: Path | str | None = None) -> ConfigEstimativas:
    """Lê a config. Arquivo ausente → erro explícito (não chute silencioso)."""

    alvo = Path(caminho) if caminho is not None else CAMINHO_CONFIG_PADRAO
    if not alvo.exists():
        raise ErroConfigEstimativas(f"Config de estimativas não encontrada: {alvo}")
    try:
        texto = alvo.read_text(encoding="utf-8")
    except OSError as exc:
        raise ErroConfigEstimativas(f"Erro lendo {alvo}: {exc}") from exc
    return ConfigEstimativas(parse_estimativas_yaml(texto), caminho=alvo)


# ===================================================================== estimador

@dataclass(slots=True)
class Cenario:
    """Um cenário (pessimista/base/otimista) com a conta aberta."""

    nome: str
    ctr: Metrica
    cvr: Metrica
    impressoes: int
    cliques: int
    vendas: float
    receita: float
    custo: float
    lucro: float
    roas: float
    linhas: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "nome": self.nome,
            "ctr": self.ctr.to_dict(),
            "cvr": self.cvr.to_dict(),
            "impressoes": self.impressoes,
            "cliques": self.cliques,
            "vendas": round(self.vendas, 2),
            "receita": round(self.receita, 2),
            "custo": round(self.custo, 2),
            "lucro": round(self.lucro, 2),
            "roas": round(self.roas, 2),
            "linhas": list(self.linhas),
        }


@dataclass(slots=True)
class ResultadoEstimador:
    """Estimativas: margem, cenários e a conta à mostra."""

    margem_por_venda: Metrica
    cpa_equilibrio: Metrica
    roas_equilibrio: Metrica
    cpa_alvo: Metrica
    ticket: Metrica
    cenarios: list[Cenario] = field(default_factory=list)
    linhas: list[str] = field(default_factory=list)
    observacoes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "margem_por_venda": self.margem_por_venda.to_dict(),
            "cpa_equilibrio": self.cpa_equilibrio.to_dict(),
            "roas_equilibrio": self.roas_equilibrio.to_dict(),
            "cpa_alvo": self.cpa_alvo.to_dict(),
            "ticket": self.ticket.to_dict(),
            "cenarios": [c.to_dict() for c in self.cenarios],
            "linhas": list(self.linhas),
            "observacoes": list(self.observacoes),
        }


class EstimadorNSI:
    """Calcula margem, cenários e o orçamento de teste."""

    def __init__(self, config: ConfigEstimativas | None = None) -> None:
        self.config = config or carregar_config_estimativas()
        self.medidor = Medidor()

    def margem(
        self,
        ticket: Metrica,
        *,
        custo_produto: float | None = None,
        frete: float | None = None,
        comissao: Metrica | None = None,
    ) -> tuple[Metrica, list[str]]:
        """margem_por_venda = ticket x (1 - taxas - reembolso) - custo - frete.

        No modo afiliado o ticket usado é a comissão recebida (o que sobra na
        mão), com custo e frete zero.
        """

        linhas: list[str] = []
        ticket_valor = ticket.numero
        if ticket_valor is None:
            return self.medidor.indisponivel(fonte="ticket", nota="sem ticket"), [
                "Sem ticket (preço ou comissão): não dá para calcular a margem."
            ]

        # Modo afiliado: quem vende é outro, e o que sobra é a comissão.
        if comissao is not None and comissao.disponivel:
            base = comissao.numero or 0.0
            origem_base = comissao.origem
            fonte_base = comissao.fonte or "comissão"
            custo = 0.0
            frete_valor = 0.0
            linhas.append(
                f"Modo afiliado: a base da margem é a comissão de R$ {base:.2f} ({origem_base})."
            )
        else:
            base = ticket_valor
            origem_base = ticket.origem
            fonte_base = ticket.fonte or "ticket"
            custo = self.config.custo_produto if custo_produto is None else float(custo_produto)
            frete_valor = self.config.frete if frete is None else float(frete)

        taxas = self.config.taxas
        reembolso = self.config.reembolso
        retido = base * (1.0 - taxas - reembolso)
        margem = retido - custo - frete_valor

        linhas.append(
            f"margem = {base:.2f} x (1 - {taxas:.3f} taxas - {reembolso:.3f} reembolso) "
            f"- {custo:.2f} custo - {frete_valor:.2f} frete = {margem:.2f}"
        )
        confianca = ticket.confianca if origem_base == ticket.origem else 0.6
        metrica = Metrica(
            valor=round(margem, 2),
            origem=ORIGEM_INFORMADO if origem_base == ORIGEM_INFORMADO else ORIGEM_ESTIMADO,
            confianca=min(0.6, confianca),
            fonte=f"cálculo sobre {fonte_base}",
            unidade="BRL",
        )
        return metrica, linhas

    def estimar(
        self,
        ticket: Metrica,
        *,
        comissao: Metrica | None = None,
        custo_produto: float | None = None,
        frete: float | None = None,
        cpa_real: Metrica | None = None,
    ) -> ResultadoEstimador:
        """Monta os 3 cenários (pessimista/base/otimista) com a conta à mostra."""

        margem, linhas_margem = self.margem(
            ticket, custo_produto=custo_produto, frete=frete, comissao=comissao
        )
        resultado = ResultadoEstimador(
            margem_por_venda=margem,
            cpa_equilibrio=self.medidor.indisponivel(),
            roas_equilibrio=self.medidor.indisponivel(),
            cpa_alvo=self.medidor.indisponivel(),
            ticket=ticket,
            linhas=list(linhas_margem),
        )

        if not margem.disponivel:
            resultado.observacoes.append(
                "Sem margem calculada: os cenários de tráfego não foram calculados."
            )
            return resultado

        cpa_equilibrio = margem.numero or 0.0
        resultado.cpa_equilibrio = self.medidor.estimado(
            cpa_equilibrio, fonte="margem por venda", unidade="BRL",
            nota="CPA de equilíbrio: o custo por acquisition que zera o lucro.",
        )

        base_receita = ticket.numero if ticket.disponivel else 0.0
        if base_receita > 0 and cpa_equilibrio > 0:
            resultado.roas_equilibrio = self.medidor.estimado(
                round(base_receita / cpa_equilibrio, 4),
                fonte="ticket / margem por venda",
                nota="ROAS de equilíbrio: abaixo disso a campanha dá prejuízo.",
            )
        else:
            resultado.roas_equilibrio = self.medidor.indisponivel(
                fonte="ticket/margem", nota="ticket ou margem sem valor"
            )

        lucro_desejado = self.config.lucro_desejado
        cpa_alvo = cpa_equilibrio * (1.0 - lucro_desejado)
        resultado.cpa_alvo = self.medidor.estimado(
            round(cpa_alvo, 2),
            fonte=f"margem x (1 - {lucro_desejado:.2f} lucro desejado)",
            unidade="BRL",
        )

        if cpa_real is not None and cpa_real.disponivel:
            resultado.observacoes.append(
                f"CPA informado pelo dono: R$ {cpa_real.numero:.2f} ({cpa_real.origem}). "
                "Use-o para comparar com o CPA alvo."
            )

        resultado.cenarios = self._cenarios(ticket, cpa_alvo, cpa_equilibrio)
        return resultado

    def _cenarios(self, ticket: Metrica, cpa_alvo: float, margem: float) -> list[Cenario]:
        """Cenários pessimista/base/otimista a partir das premissas de config.

        Conta (todas as contas à mostra, sem número solto):

        1. vendas necessárias = CPA alvo do cenário / margem por venda (o que
           esse CPA compra) — arredondado para cima, porque venda é inteira;
        2. cliques necessários = vendas / CVR do cenário;
        3. impressões necessárias = cliques / CTR do cenário;
        4. custo = impressões x CPM / 1000;
        5. receita = vendas x ticket; lucro = receita - custo.
        """

        ctr_base = self.config.ctr
        cvr_base = self.config.cvr
        cpm_base = self.config.cpm
        ticket_valor = ticket.numero or 0.0
        margem_efetiva = max(0.01, margem)

        # Multiplicadores: pessimista piora CTR/CVR e sobe o CPA.
        perfis = (
            ("pessimista", 0.7, 0.6, 1.4),
            ("base", 1.0, 1.0, 1.0),
            ("otimista", 1.4, 1.5, 0.8),
        )

        cenarios: list[Cenario] = []
        for nome, mult_ctr, mult_cvr, mult_cpa in perfis:
            ctr_cenario = ctr_base * mult_ctr
            cvr_cenario = cvr_base * mult_cvr
            cpa_cenario = max(0.01, cpa_alvo * mult_cpa)

            ctr = self.medidor.estimado(
                round(ctr_cenario, 5), fonte=f"premissa config (ctr x {mult_ctr})"
            )
            cvr = self.medidor.estimado(
                round(cvr_cenario, 5), fonte=f"premissa config (cvr x {mult_cvr})"
            )

            # 1. Vendas necessárias para o CPA alvo do cenário.
            vendas_necessarias = cpa_cenario / margem_efetiva
            vendas = math.ceil(vendas_necessarias)
            # 2. Cliques necessários.
            cliques = math.ceil(vendas / cvr_cenario) if cvr_cenario > 0 else 0
            # 3. Impressões necessárias.
            impressoes = math.ceil(cliques / ctr_cenario) if ctr_cenario > 0 else 0
            # 4. Custo pelo CPM.
            custo = impressoes * cpm_base / 1000.0
            # 5. Receita e lucro.
            receita = vendas * ticket_valor
            lucro = receita - custo
            roas = (receita / custo) if custo > 0 else 0.0
            cpa_efetivo = (custo / vendas) if vendas > 0 else 0.0

            linhas = [
                f"{nome}: CPA alvo do cenário = {cpa_alvo:.2f} x {mult_cpa} = {cpa_cenario:.2f}",
                f"  vendas necessárias = {cpa_cenario:.2f} / margem {margem_efetiva:.2f} = {vendas_necessarias:.2f} -> {vendas} venda(s)",
                f"  cliques = {vendas} / CVR {cvr_cenario * 100:.2f}% = {cliques:,}",
                f"  impressões = {cliques:,} / CTR {ctr_cenario * 100:.2f}% = {impressoes:,}",
                f"  custo = {impressoes:,} x CPM {cpm_base:.2f} / 1000 = {custo:.2f}",
                f"  receita = {vendas} x ticket {ticket_valor:.2f} = {receita:.2f}",
                f"  lucro = {receita:.2f} - {custo:.2f} = {lucro:.2f} · CPA efetivo = {cpa_efetivo:.2f} · ROAS = {roas:.2f}",
            ]
            cenarios.append(
                Cenario(
                    nome=nome,
                    ctr=ctr,
                    cvr=cvr,
                    impressoes=impressoes,
                    cliques=cliques,
                    vendas=vendas,
                    receita=receita,
                    custo=custo,
                    lucro=lucro,
                    roas=roas,
                    linhas=linhas,
                )
            )
        return cenarios


# ===================================================================== orçamento

@dataclass(slots=True)
class ResultadoOrcamento:
    """Orçamento de teste com a conta aberta."""

    cpa_alvo: Metrica
    k_cpa: float
    n_criativos: int
    gasto_por_criativo: Metrica
    orcamento_bruto: Metrica
    orcamento_minimo: Metrica
    orcamento_recomendado: Metrica
    teto: Metrica
    linhas: list[str] = field(default_factory=list)
    observacoes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "cpa_alvo": self.cpa_alvo.to_dict(),
            "k_cpa": self.k_cpa,
            "n_criativos": self.n_criativos,
            "gasto_por_criativo": self.gasto_por_criativo.to_dict(),
            "orcamento_bruto": self.orcamento_bruto.to_dict(),
            "orcamento_minimo": self.orcamento_minimo.to_dict(),
            "orcamento_recomendado": self.orcamento_recomendado.to_dict(),
            "teto": self.teto.to_dict(),
            "linhas": list(self.linhas),
            "observacoes": list(self.observacoes),
        }


class OrcamentistaNSI:
    """Monta o orçamento de teste a partir do CPA alvo."""

    def __init__(self, config: ConfigEstimativas | None = None) -> None:
        self.config = config or carregar_config_estimativas()
        self.medidor = Medidor()

    def orcamentar(
        self,
        cpa_alvo: Metrica,
        *,
        n_criativos: int | None = None,
        teto_pocket_cap: float | None = None,
    ) -> ResultadoOrcamento:
        """Calcula o orçamento de teste.

        orcamento_teste = n_criativos x (k x CPA_alvo), com piso e faixa
        recomendada. Nunca passa da cota do bolso.
        """

        criativos = n_criativos if n_criativos is not None else self.config.n_criativos
        criativos = max(1, int(criativos))
        k = self.config.k_cpa
        teto = self.config.teto_pocket_cap if teto_pocket_cap is None else float(teto_pocket_cap)

        resultado = ResultadoOrcamento(
            cpa_alvo=cpa_alvo,
            k_cpa=k,
            n_criativos=criativos,
            gasto_por_criativo=self.medidor.indisponivel(),
            orcamento_bruto=self.medidor.indisponivel(),
            orcamento_minimo=self.medidor.estimado(self.config.faixa_minima, fonte="premissa config"),
            orcamento_recomendado=self.medidor.estimado(
                self.config.faixa_recomendada, fonte="premissa config"
            ),
            teto=self.medidor.estimado(teto, fonte="premissa config (cota do bolso)"),
        )

        if not cpa_alvo.disponivel:
            resultado.linhas.append(
                "Sem CPA alvo: não dá para calcular o orçamento de teste."
            )
            resultado.observacoes.append(
                "O orçamento depende da margem; informe preço, comissão e custos."
            )
            return resultado

        cpa = cpa_alvo.numero or 0.0
        gasto_criativo = k * cpa
        bruto = criativos * gasto_criativo

        resultado.gasto_por_criativo = self.medidor.estimado(
            round(gasto_criativo, 2),
            fonte=f"{k} x CPA alvo",
            unidade="BRL",
        )
        resultado.orcamento_bruto = self.medidor.estimado(
            round(bruto, 2),
            fonte=f"{criativos} criativos x {gasto_criativo:.2f}",
            unidade="BRL",
        )

        minimo = self.config.faixa_minima
        recomendado = self.config.faixa_recomendada
        final = min(max(bruto, minimo), max(recomendado, minimo))
        # O teto do bolso manda: o orçamento nunca passa da cota.
        if teto > 0:
            final = min(final, teto)

        resultado.linhas = [
            f"gasto por criativo até decidir = k x CPA alvo = {k} x {cpa:.2f} = {gasto_criativo:.2f}",
            f"orçamento bruto = {criativos} criativo(s) x {gasto_criativo:.2f} = {bruto:.2f}",
            f"faixa mínima {minimo:.2f} · recomendada {recomendado:.2f} · teto do bolso {teto:.2f}",
            f"orçamento de teste = {final:.2f}",
        ]
        if final < bruto - 1e-9:
            resultado.observacoes.append(
                f"O orçamento foi limitado pelo teto de R$ {teto:.2f} "
                f"(bruto seria R$ {bruto:.2f})."
            )
        resultado.observacoes.append(
            "CTR, CVR e CPM aqui são premissas iniciais, não fatos: troque pelos dados "
            "reais do Gerenciador de Anúncios depois do primeiro teste."
        )
        return resultado
