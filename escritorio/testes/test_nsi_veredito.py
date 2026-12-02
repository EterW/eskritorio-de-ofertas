"""Testes do VEREDITO do agente NSI.

O veredito tem que:

* dar nota de 0 a 100;
* respeitar os pesos do config (normalizados para 100);
* usar as 4 classes da especificação;
* limitar a justificativa a 5 linhas;
* cair em DADOS INSUFICIENTES quando falta dado real;
* nunca bloquear por causa do Revisor de Risco (ele só avisa).
"""

from __future__ import annotations

import pytest

from escritorio.ia.nsi_schema import FichaOferta, Medidor
from escritorio.orquestrador.nsi_estimador import ConfigEstimativas, EstimadorNSI
from escritorio.orquestrador.nsi_veredito import (
    CLASSE_DADOS_INSUFICIENTES,
    CLASSE_NAO_VALE,
    CLASSE_TESTAR_COM_CAUTELA,
    CLASSE_VALE_TESTAR,
    VeredictadorNSI,
)

PREMISSAS = {
    "margem": {
        "taxas": 0.08,
        "reembolso": 0.05,
        "custo_produto": 20.0,
        "frete": 15.0,
        "lucro_desejado": 0.3,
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
def veredictador(config: ConfigEstimativas) -> VeredictadorNSI:
    return VeredictadorNSI(config)


def _ficha_rica() -> FichaOferta:
    """Ficha com dado de verdade em quase tudo."""

    medidor = Medidor()
    ficha = FichaOferta(
        url="https://oferta-fake.test/x",
        stack=["Kiwify", "Elementor"],
        checkout="https://oferta-fake.test/checkout",
    )
    ficha.preco = medidor.medido(197.0, fonte="página", unidade="BRL")
    ficha.preco_original = medidor.medido(297.0, fonte="página", unidade="BRL")
    ficha.nome = medidor.texto_medido("Curso", fonte="página")
    ficha.prova_social = medidor.texto_medido("Mais de 5.000 alunos", fonte="página")
    ficha.urgencia = medidor.texto_medido("Ultimas 10 vagas", fonte="página")
    ficha.sinais_escala = [
        {"sinal": "pixel instalado", "indica": "rastreamento ativo", "fonte": "html"},
        {"sinal": "prova social", "indica": "já vendeu", "fonte": "html"},
    ]
    return ficha


def _ficha_vazia() -> FichaOferta:
    return FichaOferta(url="https://vazio-fake.test/x")


class TestPesos:
    def test_pesos_somam_100(self, config: ConfigEstimativas):
        assert sum(config.pesos_veredito().values()) == pytest.approx(100.0)

    def test_pesos_fora_da_soma_sao_reescalados(self):
        """Chaves faltantes usam o padrão; a soma final continua 100."""

        config = ConfigEstimativas({"veredito": {"sinal_escala": 50, "margem_ticket": 50}})
        pesos = config.pesos_veredito()
        assert sum(pesos.values()) == pytest.approx(100.0)
        # 50 + 50 + 20 (padrão) + 15 (padrão) + 15 (padrão) = 150 -> reescalado.
        assert pesos["sinal_escala"] == pytest.approx(50 / 150 * 100)
        assert pesos["risco"] == pytest.approx(20 / 150 * 100)

    def test_fator_usa_o_peso_do_config(self, veredictador: VeredictadorNSI):
        veredito = veredictador.vereditar(_ficha_rica(), _estimativa(veredictador))
        assert veredito.fatores["sinal_escala"]["peso"] == pytest.approx(25.0)
        assert veredito.fatores["margem_ticket"]["peso"] == pytest.approx(25.0)


def _estimativa(veredictador: VeredictadorNSI):
    medidor = Medidor()
    ticket = medidor.informado(100.0, fonte="dono")
    return EstimadorNSI(veredictador.config).estimar(ticket)


class TestNota:
    def test_nota_dentro_de_0_a_100(self, veredictador: VeredictadorNSI):
        veredito = veredictador.vereditar(_ficha_rica(), _estimativa(veredictador))
        assert 0 <= veredito.nota <= 100

    def test_nota_e_inteiro(self, veredictador: VeredictadorNSI):
        veredito = veredictador.vereditar(_ficha_rica(), _estimativa(veredictador))
        assert isinstance(veredito.nota, int)

    def test_justificativa_tem_no_maximo_5_linhas(self, veredictador: VeredictadorNSI):
        veredito = veredictador.vereditar(_ficha_rica(), _estimativa(veredictador))
        assert len(veredito.justificativa) <= 5
        assert all(isinstance(linha, str) and linha for linha in veredito.justificativa)

    def test_fatores_tem_os_cinco_pesos_da_especificacao(self, veredictador: VeredictadorNSI):
        veredito = veredictador.vereditar(_ficha_rica(), _estimativa(veredictador))
        assert set(veredito.fatores) == {
            "sinal_escala",
            "margem_ticket",
            "risco",
            "facilidade_replicar",
            "saturacao",
        }


class TestClasses:
    def test_classe_esta_no_conjunto_da_especificacao(self, veredictador: VeredictadorNSI):
        veredito = veredictador.vereditar(_ficha_rica(), _estimativa(veredictador))
        assert veredito.classe in {
            CLASSE_VALE_TESTAR,
            CLASSE_TESTAR_COM_CAUTELA,
            CLASSE_NAO_VALE,
            CLASSE_DADOS_INSUFICIENTES,
        }

    def test_sem_dado_real_vira_dados_insuficientes(self, veredictador: VeredictadorNSI):
        medidor = Medidor()
        estimativa = EstimadorNSI(veredictador.config).estimar(medidor.indisponivel())
        veredito = veredictador.vereditar(_ficha_vazia(), estimativa)
        assert veredito.classe == CLASSE_DADOS_INSUFICIENTES
        assert any("Dados insuficientes" in linha for linha in veredito.justificativa)

    def test_oferta_boa_com_dado_real_nao_e_dados_insuficientes(self, veredictador: VeredictadorNSI):
        veredito = veredictador.vereditar(_ficha_rica(), _estimativa(veredictador))
        assert veredito.classe != CLASSE_DADOS_INSUFICIENTES


class TestRevisorDeRisco:
    def test_revisor_aponta_risco_sem_bloquear(self, veredictador: VeredictadorNSI):
        medidor = Medidor()
        estimativa = EstimadorNSI(veredictador.config).estimar(medidor.indisponivel())
        veredito = veredictador.vereditar(_ficha_vazia(), estimativa, com_risco=True)
        assert veredito.revisao_risco is not None
        # O risco avisa: não vira erro nem impede o veredito.
        assert veredito.nota >= 0
        assert veredito.classe in {
            CLASSE_VALE_TESTAR,
            CLASSE_TESTAR_COM_CAUTELA,
            CLASSE_NAO_VALE,
            CLASSE_DADOS_INSUFICIENTES,
        }

    def test_oferta_sem_preco_gera_risco_de_oferta_fraca(self, veredictador: VeredictadorNSI):
        medidor = Medidor()
        estimativa = EstimadorNSI(veredictador.config).estimar(medidor.indisponivel())
        veredito = veredictador.vereditar(_ficha_vazia(), estimativa, com_risco=True)
        tipos = {risco.tipo for risco in veredito.revisao_risco.riscos}
        assert "oferta fraca" in tipos

    def test_oferta_com_preco_e_prova_social_nao_gera_oferta_fraca(self, veredictador: VeredictadorNSI):
        veredito = veredictador.vereditar(_ficha_rica(), _estimativa(veredictador), com_risco=True)
        tipos = {risco.tipo for risco in veredito.revisao_risco.riscos}
        assert "oferta fraca" not in tipos

    def test_sem_revisao_o_veredito_ainda_sai(self, veredictador: VeredictadorNSI):
        veredito = veredictador.vereditar(_ficha_rica(), _estimativa(veredictador), com_risco=False)
        assert veredito.revisao_risco is None
        assert veredito.nota >= 0
