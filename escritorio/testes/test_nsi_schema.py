"""Testes do schema de métricas do agente NSI.

Regra 4 da especificação: todo número leva etiqueta de origem
(medido | estimado | informado_pelo_dono | indisponivel) e nunca se inventa
número. Este teste trava essa regra.
"""

from __future__ import annotations

import pytest

from escritorio.ia.nsi_schema import (
    ORIGEM_ESTIMADO,
    ORIGEM_INDISPONIVEL,
    ORIGEM_INFORMADO,
    ORIGEM_MEDIDO,
    ORIGENS_VALIDAS,
    FichaOferta,
    Metrica,
    Medidor,
    metrica_indisponivel,
    metricas_para_dict,
)


class TestMetrica:
    def test_aceita_as_quatro_origens(self):
        assert ORIGENS_VALIDAS == (
            "medido",
            "estimado",
            "informado_pelo_dono",
            "indisponivel",
        )

    def test_origem_invalida_e_erro(self):
        with pytest.raises(ValueError, match="Origem inválida"):
            Metrica(valor=1.0, origem="inventado", confianca=0.5)

    def test_confianca_fora_do_intervalo_e_erro(self):
        with pytest.raises(ValueError, match="Confiança"):
            Metrica(valor=1.0, origem=ORIGEM_MEDIDO, confianca=1.5)

    def test_valor_none_exige_origem_indisponivel(self):
        with pytest.raises(ValueError, match="indisponivel"):
            Metrica(valor=None, origem=ORIGEM_MEDIDO, confianca=0.5)

    def test_valor_nao_finito_e_erro(self):
        with pytest.raises(ValueError, match="não finito"):
            Metrica(valor=float("inf"), origem=ORIGEM_MEDIDO, confianca=0.5)

    def test_formato_mostra_a_etiqueta(self):
        metrica = Metrica(valor=1234.5, origem=ORIGEM_MEDIDO, confianca=0.9, unidade="BRL")
        texto = metrica.formatado(prefixo="R$ ")
        assert "1.234,50" in texto
        assert "BRL" in texto
        assert "[medido]" in texto

    def test_indisponivel_nao_vira_zero(self):
        metrica = metrica_indisponivel("sem dado")
        assert metrica.valor is None
        assert metrica.numero is None
        assert metrica.formatado() == "indisponível"

    def test_to_dict_mantem_a_origem(self):
        metrica = Metrica(valor=10.0, origem=ORIGEM_ESTIMADO, confianca=0.3)
        dados = metrica.to_dict()
        assert dados["origem"] == "estimado"
        assert dados["valor"] == 10.0
        assert dados["confianca"] == 0.3


class TestMedidor:
    def test_cada_fabrica_tem_a_origem_certa(self):
        medidor = Medidor()
        assert medidor.medido(1.0).origem == ORIGEM_MEDIDO
        assert medidor.estimado(1.0).origem == ORIGEM_ESTIMADO
        assert medidor.informado(1.0).origem == ORIGEM_INFORMADO
        assert medidor.indisponivel().origem == ORIGEM_INDISPONIVEL

    def test_none_vira_indisponivel(self):
        medidor = Medidor()
        assert not medidor.medido(None).disponivel
        assert not medidor.estimado(None).disponivel
        assert not medidor.informado(None).disponivel

    def test_valor_none_nao_perde_a_nota(self):
        medidor = Medidor()
        metrica = medidor.medido(None, nota="preço não apareceu")
        assert metrica.nota == "preço não apareceu"
        assert metrica.origem == ORIGEM_INDISPONIVEL

    def test_confianca_padrao_por_origem(self):
        medidor = Medidor()
        assert medidor.medido(1.0).confianca > medidor.informado(1.0).confianca
        assert medidor.informado(1.0).confianca > medidor.estimado(1.0).confianca
        assert medidor.indisponivel().confianca == 0.0


class TestFichaOferta:
    def test_ficha_vazia_tem_metricas_indisponiveis(self):
        ficha = FichaOferta(url="https://exemplo.com")
        assert ficha.preco.origem == ORIGEM_INDISPONIVEL
        assert ficha.comissao.origem == ORIGEM_INDISPONIVEL
        assert ficha.preco.valor is None

    def test_to_dict_serializa_tudo(self):
        ficha = FichaOferta(url="https://exemplo.com", stack=["Kiwify"])
        dados = ficha.to_dict()
        assert dados["url"] == "https://exemplo.com"
        assert dados["stack"] == ["Kiwify"]
        assert dados["preco"]["origem"] == ORIGEM_INDISPONIVEL

    def test_metricas_para_dict(self):
        medidor = Medidor()
        dados = metricas_para_dict({"preco": medidor.medido(10.0)})
        assert dados["preco"]["origem"] == ORIGEM_MEDIDO
