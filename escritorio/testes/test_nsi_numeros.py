"""Testes da guarda de número: o LLM local não inventa valor.

O LLM local (qwen3:4b-instruct) é bom em texto e ruim em contenção numérica.
Sem esta guarda, ele escreve "CPA abaixo de R$ 20,00" e "CTR acima de 3%"
quando o contexto só tinha o CPA alvo — e esses números viram decisão de
dinheiro do dono.

Regra testada: todo número que sai do LLM e não está no contexto vira
``indisponível``.
"""

from __future__ import annotations

import asyncio
from typing import Any

from escritorio.ia.nsi_schema import FichaOferta, Medidor
from escritorio.orquestrador.nsi_estrategista import Estrategista
from escritorio.orquestrador.nsi_material import GeradorMaterial
from escritorio.orquestrador.nsi_numeros import (
    lista_sem_numeros,
    numeros_do_contexto,
    sem_numeros_inventados,
)
from escritorio.orquestrador.nsi_redteam import RedTeam
from escritorio.orquestrador.nsi_trafego import AnalistaTrafego

MEDIDOR = Medidor()


class ClienteFalso:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload

    async def chat_json_livre(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        json_schema: dict[str, Any],
        max_attempts: int = 2,
    ) -> dict[str, Any]:
        return dict(self.payload)


def _ficha() -> FichaOferta:
    return FichaOferta(
        url="https://oferta-fake.test/curso",
        nome=MEDIDOR.texto_medido("Curso", fonte="og:title"),
        preco=MEDIDOR.medido(197.0, fonte="HTML"),
        preco_original=MEDIDOR.medido(297.0, fonte="HTML"),
        garantia=MEDIDOR.texto_medido("Garantia de 7 dias", fonte="texto"),
        utms=["utm_source=facebook"],
        stack=["Kiwify"],
        pixels=["Meta Pixel"],
    )


class TestGuardaDeNumero:
    def test_numero_inexistente_vira_indisponivel(self) -> None:
        permitidos = numeros_do_contexto("R$ 18,16")
        resultado = sem_numeros_inventados("CPA abaixo de R$ 20,00", permitidos)
        assert "20,00" not in resultado
        assert "indisponível" in resultado

    def test_numero_do_contexto_passa(self) -> None:
        permitidos = numeros_do_contexto("R$ 18,16")
        resultado = sem_numeros_inventados("CPA alvo de R$ 18,16", permitidos)
        assert "18,16" in resultado
        assert "indisponível" not in resultado

    def test_aceita_formato_americano(self) -> None:
        permitidos = numeros_do_contexto("R$ 29,82")
        resultado = sem_numeros_inventados("preço de R$ 29.82", permitidos)
        assert "29.82" in resultado
        assert "indisponível" not in resultado

    def test_porcentagem_inventada_vira_indisponivel(self) -> None:
        permitidos = numeros_do_contexto("R$ 18,16")
        resultado = sem_numeros_inventados("CTR acima de 3%", permitidos)
        assert "3%" not in resultado
        assert "indisponível" in resultado

    def test_numeros_pequenos_sao_preservados(self) -> None:
        # 7 dias, 3 criativos: números de contagem não são inventados.
        permitidos = numeros_do_contexto("7 dias", "3 criativos")
        resultado = sem_numeros_inventados("rodar 3 criativos por 7 dias", permitidos)
        assert "3 criativos" in resultado
        assert "7 dias" in resultado

    def test_porcentagem_nunca_passa_mesmo_na_lista(self) -> None:
        # Métrica de campanha só existe no painel do dono.
        permitidos = numeros_do_contexto("3%")
        resultado = sem_numeros_inventados("CTR de 3%", permitidos)
        assert "3%" not in resultado
        assert "indisponível" in resultado

    def test_multiplicador_nunca_passa(self) -> None:
        permitidos = numeros_do_contexto("3x")
        resultado = sem_numeros_inventados("ROAS de 3x", permitidos)
        assert "3x" not in resultado
        assert "indisponível" in resultado

    def test_faixa_numerica_vira_indisponivel_com_espaco(self) -> None:
        resultado = sem_numeros_inventados("público de 25-40 anos", set())
        assert "25-40" not in resultado
        assert "indisponível anos" in resultado

    def test_unidade_solta_some(self) -> None:
        resultado = sem_numeros_inventados("abaixo de R$ 20,00 BRL", set())
        assert "indisponível BRL" not in resultado
        assert "indisponível" in resultado

    def test_limite_comparativo_fica_legivel(self) -> None:
        # "acima de indisponível" não lê como frase: o colchete marca que
        # ali caberia um número.
        resultado = sem_numeros_inventados("CPA acima de R$ 25,00", set())
        assert "acima de [indisponível]" in resultado

    def test_comparacao_com_operador(self) -> None:
        resultado = sem_numeros_inventados("se CPA < R$ 25,00, continuar", set())
        assert "< [indisponível]" in resultado

    def test_ultrapassar_indisponivel_fica_legivel(self) -> None:
        resultado = sem_numeros_inventados("O CPA ultrapassar R$ 25,00", set())
        assert "ultrapassar [indisponível]" in resultado

    def test_sufixo_de_mais_nao_deixa_lixo(self) -> None:
        # "100+ cliques" — o "+" não pode sobrar solto.
        resultado = sem_numeros_inventados("se houver 100+ cliques, manter", set())
        assert "100" not in resultado
        assert "+" not in resultado
        assert "indisponível cliques" in resultado

    def test_lista_aplica_a_guarda(self) -> None:
        permitidos = numeros_do_contexto("R$ 18,16")
        resultado = lista_sem_numeros(["CPA R$ 20,00", "CPA R$ 18,16"], permitidos)
        assert "20,00" not in resultado[0]
        assert "18,16" in resultado[1]


class TestGuardaNosBlocos:
    def test_estrategista_remove_cpa_inventado(self) -> None:
        cliente = ClienteFalso({
            "angulo": "ângulo",
            "promessa": "promessa",
            "estrutura_oferta": ["dor"],
            "funil": ["tráfego"],
            "stack_sugerida": ["Meta Ads"],
            "plano_7_dias": ["Dia 4: pausar se o CPA passar de R$ 20,00"],
            "metricas_decisao": ["CPA alvo de R$ 18,16"],
            "criterio_parada": ["CPA acima de R$ 25,00"],
            "hipoteses": ["público de 25-40 anos"],
        })
        resultado = asyncio.run(Estrategista(cliente).planejar_com_llm(
            _ficha(), cpa_alvo="R$ 18,16 [estimado]", orcamento="R$ 136,20 [estimado]"
        ))
        texto = " ".join(resultado.plano_7_dias + resultado.metricas_decisao + resultado.criterio_parada)
        assert "20,00" not in texto
        assert "25,00" not in texto
        assert "18,16" in texto

    def test_estrategista_remove_publico_inventado(self) -> None:
        cliente = ClienteFalso({
            "angulo": "ângulo",
            "promessa": "promessa",
            "estrutura_oferta": [],
            "funil": [],
            "stack_sugerida": [],
            "plano_7_dias": [],
            "metricas_decisao": [],
            "criterio_parada": [],
            "hipoteses": ["público de 25-40 anos"],
        })
        resultado = asyncio.run(Estrategista(cliente).planejar_com_llm(_ficha()))
        assert "25-40" not in " ".join(t.descricao for t in resultado.taticas)

    def test_red_team_remove_numero_inventado(self) -> None:
        cliente = ClienteFalso({
            "riscos": [{
                "tipo": "margem",
                "nivel": "alto",
                "descricao": "comissão de R$ 99,00 não confere",
                "o_que_verificar": "confirmar taxa de R$ 50,00",
            }],
            "fragilidades": ["conversão de 12%"],
            "invalidadores": ["preço de R$ 10,00"],
            "avisos_legais": [],
            "conclusao": "margem de R$ 30,00",
        })
        resultado = asyncio.run(RedTeam(cliente).revisar_com_llm(_ficha()))
        texto = " ".join(r.descricao + r.o_que_verificar for r in resultado.riscos)
        assert "99,00" not in texto
        assert "50,00" not in texto
        assert "30,00" not in resultado.conclusao

    def test_trafego_remove_numero_inventado(self) -> None:
        cliente = ClienteFalso({
            "origens": [{"origem": "social", "evidencia": "5.000 cliques", "fonte": "llm"}],
            "sinais": [{"sinal": "escala", "indica": "10.000 vendas", "fonte": "llm"}],
            "utms": ["utm_source=facebook"],
            "lacunas": ["gasto de R$ 3.000,00"],
        })
        resultado = asyncio.run(AnalistaTrafego(cliente).analisar_com_llm(_ficha()))
        texto = " ".join(
            [item["evidencia"] for item in resultado.origens]
            + [item["indica"] for item in resultado.sinais]
            + resultado.lacunas
        )
        assert "5.000" not in texto
        assert "10.000" not in texto
        assert "3.000,00" not in texto

    def test_material_remove_preco_inventado(self) -> None:
        cliente = ClienteFalso({
            "gancho": "Por menos de R$ 9,90",
            "roteiro": ["Bloco com R$ 999,00"],
            "cta": "Comenta EU QUERO",
            "legenda": "R$ 5,00",
            "hashtags": [],
        })
        material = asyncio.run(GeradorMaterial(cliente).gerar(
            _ficha(), angulo="a", estrutura=[], palavra_cta="EU QUERO"
        ))
        texto = " ".join([material.gancho, *material.roteiro, material.legenda])
        assert "9,90" not in texto
        assert "999,00" not in texto
        assert "5,00" not in texto
        assert "indisponível" in texto
