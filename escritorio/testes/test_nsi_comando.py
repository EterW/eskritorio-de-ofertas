"""Testes do parser do comando NSI e dos níveis de análise.

O parser é função pura: não toca em rede, banco nem disco.
"""

from __future__ import annotations

import pytest

from escritorio.ia.nsi_comando import (
    NIVEL_COMPLETO,
    NIVEL_ESTIMATIVAS,
    NIVEL_FICHA_RAPIDA,
    NIVEL_PADRAO,
    USO_NSI,
    e_comando_nsi,
    extrair_nivel,
    interpretar_nsi,
)


def _comando(texto: str):
    resultado = interpretar_nsi(texto)
    assert not isinstance(resultado, str), resultado
    return resultado[0]


def _erro(texto: str) -> str:
    resultado = interpretar_nsi(texto)
    assert isinstance(resultado, str), resultado
    return resultado


class TestDeteccaoDeComando:
    def test_reconhece_nsi_no_comeco(self):
        assert e_comando_nsi("NSI https://exemplo.com")
        assert e_comando_nsi("nsi https://exemplo.com")
        assert e_comando_nsi("/nsi https://exemplo.com")

    def test_nao_reconhece_nsi_no_meio(self):
        assert not e_comando_nsi("olá, preciso do NSI hoje")
        assert not e_comando_nsi("")
        assert not e_comando_nsi("   ")


class TestNiveis:
    def test_padrao_e_nivel_3(self):
        assert NIVEL_PADRAO == NIVEL_COMPLETO == 3
        comando = _comando("NSI https://exemplo.com")
        assert comando.nivel == 3
        assert comando.completo
        assert comando.com_estimativas
        assert comando.com_coleta

    @pytest.mark.parametrize(
        ("texto", "esperado"),
        [
            ("NSI 1 https://exemplo.com", NIVEL_FICHA_RAPIDA),
            ("NSI 2 https://exemplo.com", NIVEL_ESTIMATIVAS),
            ("NSI 3 https://exemplo.com", NIVEL_COMPLETO),
            ("NSI nível 1 https://exemplo.com", NIVEL_FICHA_RAPIDA),
            ("NSI nivel 2 https://exemplo.com", NIVEL_ESTIMATIVAS),
        ],
    )
    def test_extrai_nivel(self, texto: str, esperado: int):
        comando = _comando(texto)
        assert comando.nivel == esperado
        assert extrair_nivel(texto) == esperado

    def test_nivel_1_nao_tem_estimativas(self):
        comando = _comando("NSI 1 https://exemplo.com")
        assert not comando.completo
        assert not comando.com_estimativas
        assert comando.com_coleta

    def test_nivel_2_tem_estimativas_mas_nao_veredito(self):
        comando = _comando("NSI 2 https://exemplo.com")
        assert comando.com_estimativas
        assert not comando.completo

    def test_nivel_invalido_vira_erro(self):
        erro = _erro("NSI 7 https://exemplo.com")
        assert "Nível inválido" in erro
        assert USO_NSI in erro


class TestUrl:
    def test_url_colada_em_texto_livre(self):
        comando = _comando("analisa isso para mim: https://exemplo.com/oferta?a=1")
        assert comando.url == "https://exemplo.com/oferta?a=1"

    def test_url_sem_esquema_ganha_https(self):
        comando = _comando("NSI exemplo.com/loja")
        assert comando.url == "https://exemplo.com/loja"

    def test_sem_url_vira_erro_com_uso(self):
        erro = _erro("NSI")
        assert USO_NSI in erro

    def test_texto_vazio_vira_uso(self):
        assert _erro("") == USO_NSI

    def test_pontuacao_final_sai_da_url(self):
        comando = _comando("NSI https://exemplo.com/oferta.")
        assert comando.url == "https://exemplo.com/oferta"


class TestObservacoes:
    def test_observacoes_ficam_de_fora_da_url(self):
        comando = _comando("NSI https://exemplo.com/a minha comissão é 40 por cento")
        assert comando.url == "https://exemplo.com/a"
        assert "comissão" in comando.observacoes

    def test_parametros_numericos_sao_extraidos(self):
        comando = _comando("NSI https://exemplo.com/a ticket=97 cpa=12,5")
        assert comando.parametros["ticket"] == 97.0
        assert comando.parametros["cpa"] == 12.5
        # O texto dos parâmetros não polui as observações livres.
        assert "ticket=97" not in comando.observacoes

    def test_parametro_com_milhares(self):
        comando = _comando("NSI https://exemplo.com/a ticket=1.200")
        assert comando.parametros["ticket"] == 1200.0

    def test_to_dict_serializa(self):
        dados = _comando("NSI 2 https://exemplo.com/a").to_dict()
        assert dados["url"] == "https://exemplo.com/a"
        assert dados["nivel"] == 2
        assert dados["observacoes"] == ""
