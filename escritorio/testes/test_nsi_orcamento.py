"""Testes das fórmulas de orçamento do agente NSI.

Os números são conferidos à mão, linha por linha. Se a fórmula mudar, este
teste quebra — é a trava de verdade.

Fórmulas (docs/agente_nsi_ofertas.md):

    margem_por_venda = ticket x (1 - taxas - reembolso) - custo_produto - frete
    CPA_equilibrio   = margem_por_venda
    ROAS_equilibrio  = ticket / CPA_equilibrio
    CPA_alvo         = CPA_equilibrio x (1 - lucro_desejado)
    gasto_por_criativo_ate_decidir = k x CPA_alvo
    orcamento_teste  = n_criativos x gasto_por_criativo_ate_decidir
"""

from __future__ import annotations

import pytest

from escritorio.ia.nsi_schema import Medidor
from escritorio.orquestrador.nsi_estimador import (
    ConfigEstimativas,
    EstimadorNSI,
    OrcamentistaNSI,
    ErroConfigEstimativas,
    carregar_config_estimativas,
    parse_estimativas_yaml,
)

# Premissas fixas para o teste: sem depender do YAML do projeto.
PREMISSAS = {
    "margem": {
        "taxas": 0.08,
        "reembolso": 0.05,
        "custo_produto": 20.0,
        "frete": 15.0,
        "lucro_desejado": 0.3,
    },
    "orcamento": {
        "n_criativos": 3,
        "k_cpa": 2.5,
        "faixa_minima": 50.0,
        "faixa_recomendada": 150.0,
        "teto_pocket_cap": 150.0,
    },
    "veredito": {
        "sinal_escala": 25,
        "margem_ticket": 25,
        "risco": 20,
        "facilidade_replicar": 15,
        "saturacao": 15,
    },
    "classes": {"vale_testar": 70, "teste_com_cautela": 45},
}


@pytest.fixture()
def config() -> ConfigEstimativas:
    return ConfigEstimativas(PREMISSAS)


@pytest.fixture()
def estimador(config: ConfigEstimativas) -> EstimadorNSI:
    return EstimadorNSI(config)


@pytest.fixture()
def orcamentista(config: ConfigEstimativas) -> OrcamentistaNSI:
    return OrcamentistaNSI(config)


class TestMargem:
    def test_conta_a_mao(self, estimador: EstimadorNSI):
        """ticket 100, taxas 8%, reembolso 5%, custo 20, frete 15.

        100 x (1 - 0.08 - 0.05) = 100 x 0.87 = 87.00
        87.00 - 20.00 - 15.00 = 52.00
        """
        medidor = Medidor()
        ticket = medidor.informado(100.0, fonte="dono", unidade="BRL")
        margem, linhas = estimador.margem(ticket)
        assert margem.numero == pytest.approx(52.0)
        assert margem.origem == "informado_pelo_dono"
        # A conta fica à mostra, com as premissas usadas.
        assert any("0.080" in linha and "0.050" in linha for linha in linhas)
        assert any("52.00" in linha for linha in linhas)

    def test_sem_ticket_margem_e_indisponivel(self, estimador: EstimadorNSI):
        medidor = Medidor()
        margem, linhas = estimador.margem(medidor.indisponivel())
        assert not margem.disponivel
        assert margem.origem == "indisponivel"
        assert linhas

    def test_modo_afiliado_usa_comissao_e_zera_custo(self, estimador: EstimadorNSI):
        """ticket 197 (preço), comissao 40 (o que sobra na mão).

        40 x (1 - 0.08 - 0.05) = 40 x 0.87 = 34.80
        custo e frete são 0 no modo afiliado.
        """
        medidor = Medidor()
        ticket = medidor.medido(197.0, fonte="página", unidade="BRL")
        comissao = medidor.informado(40.0, fonte="dono", unidade="BRL")
        margem, linhas = estimador.margem(ticket, comissao=comissao)
        assert margem.numero == pytest.approx(34.8)
        assert any("afiliado" in linha.lower() for linha in linhas)


class TestCpaEroas:
    def test_cpa_equilibrio_iguala_margem(self, estimador: EstimadorNSI):
        medidor = Medidor()
        ticket = medidor.informado(100.0, fonte="dono")
        resultado = estimador.estimar(ticket)
        # margem 52.00 -> CPA de equilíbrio 52.00
        assert resultado.cpa_equilibrio.numero == pytest.approx(52.0)
        assert resultado.cpa_equilibrio.origem == "estimado"

    def test_roas_equilibrio_calculado_a_mao(self, estimador: EstimadorNSI):
        """ticket 100 / margem 52 = 1.923076..."""
        medidor = Medidor()
        ticket = medidor.informado(100.0, fonte="dono")
        resultado = estimador.estimar(ticket)
        assert resultado.roas_equilibrio.numero == pytest.approx(100.0 / 52.0, rel=1e-4)

    def test_cpa_alvo_calculado_a_mao(self, estimador: EstimadorNSI):
        """margem 52 x (1 - 0.3 lucro desejado) = 36.40"""
        medidor = Medidor()
        ticket = medidor.informado(100.0, fonte="dono")
        resultado = estimador.estimar(ticket)
        assert resultado.cpa_alvo.numero == pytest.approx(36.4)

    def test_ticket_indisponivel_derruba_tudo(self, estimador: EstimadorNSI):
        medidor = Medidor()
        resultado = estimador.estimar(medidor.indisponivel())
        assert not resultado.margem_por_venda.disponivel
        assert not resultado.cpa_alvo.disponivel
        assert not resultado.cenarios
        assert resultado.observacoes


class TestOrcamento:
    def test_conta_completa_a_mao(self, estimador: EstimadorNSI, orcamentista: OrcamentistaNSI):
        """CPA alvo 36.40, k 2.5, 3 criativos.

        gasto por criativo = 2.5 x 36.40 = 91.00
        orçamento bruto     = 3 x 91.00 = 273.00
        """
        medidor = Medidor()
        ticket = medidor.informado(100.0, fonte="dono")
        estimativa = estimador.estimar(ticket)
        orcamento = orcamentista.orcamentar(estimativa.cpa_alvo)

        assert orcamento.gasto_por_criativo.numero == pytest.approx(91.0)
        assert orcamento.orcamento_bruto.numero == pytest.approx(273.0)
        # O teto do bolso (150) corta o bruto (273).
        assert orcamento.teto.numero == pytest.approx(150.0)
        assert any("limitado pelo teto" in nota for nota in orcamento.observacoes)

    def test_faixa_minima_e_recomendada(self, estimador: EstimadorNSI, orcamentista: OrcamentistaNSI):
        medidor = Medidor()
        ticket = medidor.informado(100.0, fonte="dono")
        estimativa = estimador.estimar(ticket)
        orcamento = orcamentista.orcamentar(estimativa.cpa_alvo)
        assert orcamento.orcamento_minimo.numero == pytest.approx(50.0)
        assert orcamento.orcamento_recomendado.numero == pytest.approx(150.0)

    def test_n_criativos_do_dono_muda_a_conta(self, estimador: EstimadorNSI, orcamentista: OrcamentistaNSI):
        """1 criativo: 1 x 91.00 = 91.00 (dentro da faixa, não bate no teto)."""
        medidor = Medidor()
        ticket = medidor.informado(100.0, fonte="dono")
        estimativa = estimador.estimar(ticket)
        orcamento = orcamentista.orcamentar(estimativa.cpa_alvo, n_criativos=1)
        assert orcamento.n_criativos == 1
        assert orcamento.orcamento_bruto.numero == pytest.approx(91.0)

    def test_sem_cpa_alvo_orcamento_e_indisponivel(self, orcamentista: OrcamentistaNSI):
        medidor = Medidor()
        orcamento = orcamentista.orcamentar(medidor.indisponivel())
        assert not orcamento.gasto_por_criativo.disponivel
        assert not orcamento.orcamento_bruto.disponivel
        assert orcamento.linhas

    def test_n_criativos_zero_vira_um(self, orcamentista: OrcamentistaNSI):
        medidor = Medidor()
        orcamento = orcamentista.orcamentar(medidor.estimado(10.0), n_criativos=0)
        assert orcamento.n_criativos == 1


class TestCenarios:
    def test_tres_cenarios_nomeados(self, estimador: EstimadorNSI):
        medidor = Medidor()
        resultado = estimador.estimar(medidor.informado(100.0, fonte="dono"))
        assert [c.nome for c in resultado.cenarios] == ["pessimista", "base", "otimista"]

    def test_cenario_base_usa_premissa_crua(self, estimador: EstimadorNSI):
        medidor = Medidor()
        resultado = estimador.estimar(medidor.informado(100.0, fonte="dono"))
        base = resultado.cenarios[1]
        assert base.ctr.valor == pytest.approx(0.01)
        assert base.cvr.valor == pytest.approx(0.02)

    def test_cenarios_tem_a_conta_a_mostra(self, estimador: EstimadorNSI):
        medidor = Medidor()
        resultado = estimador.estimar(medidor.informado(100.0, fonte="dono"))
        for cenario in resultado.cenarios:
            assert cenario.linhas
            assert any("impressões" in linha for linha in cenario.linhas)
            assert any("lucro" in linha for linha in cenario.linhas)

    def test_conta_do_cenario_base_conferida_a_mao(self, estimador: EstimadorNSI):
        """A conta do cenário base tem que fechar.

        Premissas: ticket 100, taxas 8%, reembolso 5%, custo 20, frete 15,
        lucro desejado 30%, CTR 1%, CVR 2%, CPM 20.

        margem      = 100 x 0.87 - 20 - 15 = 52.00
        CPA alvo    = 52.00 x 0.70         = 36.40
        vendas      = 36.40 / 52.00 = 0.70 -> 1 venda (arredonda pra cima)
        cliques     = 1 / 0.02             = 50
        impressões  = 50 / 0.01            = 5.000
        custo       = 5.000 x 20 / 1000    = 100.00
        receita     = 1 x 100              = 100.00
        lucro       = 100.00 - 100.00      = 0.00
        """
        medidor = Medidor()
        resultado = estimador.estimar(medidor.informado(100.0, fonte="dono"))
        base = resultado.cenarios[1]
        assert base.vendas == 1
        assert base.cliques == 50
        assert base.impressoes == 5000
        assert base.custo == pytest.approx(100.0)
        assert base.receita == pytest.approx(100.0)
        assert base.lucro == pytest.approx(0.0)

    def test_custo_é_coerente_com_impressoes_e_cpm(self, estimador: EstimadorNSI):
        """O custo tem que ser sempre impressões x CPM / 1000."""

        medidor = Medidor()
        resultado = estimador.estimar(medidor.informado(197.0, fonte="dono"))
        for cenario in resultado.cenarios:
            esperado = cenario.impressoes * estimador.config.cpm / 1000.0
            assert cenario.custo == pytest.approx(esperado)
            # ROAS = receita / custo, sem número solto.
            if cenario.custo > 0:
                assert cenario.roas == pytest.approx(cenario.receita / cenario.custo)

    def test_cenario_pessimista_custa_mais_que_o_base(self, estimador: EstimadorNSI):
        medidor = Medidor()
        resultado = estimador.estimar(medidor.informado(100.0, fonte="dono"))
        pessimista, base, otimista = resultado.cenarios
        assert pessimista.custo > base.custo
        assert otimista.custo < base.custo


class TestConfigEstimativas:
    def test_parse_de_mapa_aninhado(self):
        dados = parse_estimativas_yaml(
            "margem:\n  taxas: 0.08\n  frete: 10.5\norcamento:\n  n_criativos: 3\n"
        )
        assert dados["margem"]["taxas"] == 0.08
        assert dados["margem"]["frete"] == 10.5
        assert dados["orcamento"]["n_criativos"] == 3

    def test_comentario_e_aspas(self):
        dados = parse_estimativas_yaml('margem:\n  user_agent: "agente #1"  # comentário\n')
        assert dados["margem"]["user_agent"] == "agente #1"

    def test_tabulacao_e_erro(self):
        with pytest.raises(ErroConfigEstimativas):
            parse_estimativas_yaml("margem:\n\ttaxas: 0.08\n")

    def test_formato_nao_suportado_e_erro(self):
        with pytest.raises(ErroConfigEstimativas):
            parse_estimativas_yaml("margem:\n  taxas: [1, 2, 3]\n")

    def test_config_inexistente_e_erro(self):
        with pytest.raises(ErroConfigEstimativas):
            carregar_config_estimativas("arquivo/que/nao/existe.yaml")

    def test_config_real_do_projeto_carrega(self):
        config = carregar_config_estimativas()
        assert config.taxas > 0
        assert config.n_criativos >= 1
        assert 2.0 <= config.k_cpa <= 3.0
        assert abs(sum(config.pesos_veredito().values()) - 100.0) < 1e-6
