"""Testes do ANALISTA DE TRÁFEGO E ESCALA, do RED TEAM e do ESTRATEGISTA.

Contrato dos três blocos novos:

* o determinístico funciona sozinho (sem Ollama) e nunca quebra;
* o LLM local só reorganiza os fatos coletados — sem Ollama, o bloco
  continua e registra a limitação;
* RED TEAM só avisa: não bloqueia nem altera o veredito;
* ESTRATEGISTA: toda tática carrega a fonte pesquisada ou o rótulo
  "hipótese" — sem busca web, tudo é hipótese.
"""

from __future__ import annotations

import asyncio
from typing import Any


from escritorio.ia.nsi_schema import FichaOferta, Medidor
from escritorio.orquestrador.nsi_estrategista import (
    ROTULO_HIPOTESE,
    Estrategista,
)
from escritorio.orquestrador.nsi_redteam import RedTeam
from escritorio.orquestrador.nsi_trafego import AnalistaTrafego

MEDIDOR = Medidor()


def _ficha(**kwargs: Any) -> FichaOferta:
    """Uma ficha de oferta com dados plausíveis (todos medidos)."""

    base: dict[str, Any] = {
        "url": "https://oferta-fake.test/curso",
        "url_final": "https://oferta-fake.test/curso",
        "status_http": 200,
        "nome": MEDIDOR.texto_medido("Curso de Tráfego Pago", fonte="og:title"),
        "preco": MEDIDOR.medido(197.0, fonte="HTML"),
        "preco_original": MEDIDOR.medido(297.0, fonte="HTML"),
        "comissao": MEDIDOR.indisponivel(fonte="página"),
        "garantia": MEDIDOR.texto_medido("Garantia de 7 dias incondicional", fonte="texto"),
        "urgencia": MEDIDOR.texto_medido("Ultimas 10 vagas", fonte="texto"),
        "prova_social": MEDIDOR.texto_medido("Mais de 5.000 alunos já compraram", fonte="texto"),
        "plataforma": "Kiwify",
        "checkout": "https://oferta-fake.test/checkout",
        "stack": ["Kiwify"],
        "pixels": ["Meta Pixel", "Google Tag Manager (gtag)"],
        "tags": ["UTM", "container GTM"],
        "utms": ["utm_source=facebook", "utm_campaign=teste"],
        "cnpj": "12.345.678/0001-90",
        "contatos": ["ofertas@exemplo-fake.test"],
        "politicas": ["privacidade"],
        "avisos_legais": ["Resultados não são garantidos"],
        "links_funil": [{"tipo": "checkout", "url": "https://oferta-fake.test/checkout", "rotulo": "Comprar"}],
        "origem_trafego": [{"origem": "social", "evidencia": "utm_source=facebook", "fonte": "utm"}],
        "sinais_escala": [
            {"sinal": "pixel de rastreamento instalado", "indica": "existe rastreamento", "fonte": "html"},
            {"sinal": "prova social", "indica": "já vendeu", "fonte": "html"},
        ],
    }
    base.update(kwargs)
    return FichaOferta(**base)


class ClienteFalso:
    """Cliente Ollama falso: devolve o payload e conta as chamadas."""

    def __init__(self, payload: dict[str, Any] | None = None, *, erro: Exception | None = None) -> None:
        self.payload = payload or {}
        self.erro = erro
        self.chamadas: list[dict[str, Any]] = []

    async def chat_json_livre(
        self,
        model: str,
        messages: list[dict[str, str]],
        *,
        json_schema: dict[str, Any],
        max_attempts: int = 2,
    ) -> dict[str, Any]:
        self.chamadas.append({"model": model, "messages": messages, "schema": json_schema})
        if self.erro is not None:
            raise self.erro
        return dict(self.payload)


# ===================================================================== tráfego

class TestAnalistaTrafego:
    def test_classifica_origem_pela_utm(self) -> None:
        resultado = AnalistaTrafego().analisar(_ficha())
        origens = [item["origem"] for item in resultado.origens]
        assert "social" in origens
        assert resultado.utms == ["utm_source=facebook", "utm_campaign=teste"]

    def test_url_sem_utm_vira_direto(self) -> None:
        ficha = _ficha(utms=[], origem_trafego=[])
        resultado = AnalistaTrafego().analisar(ficha)
        assert resultado.origens == [{"origem": "direto", "evidencia": "sem UTM na URL", "fonte": "url"}]

    def test_busca_paga_reconhece_gclid(self) -> None:
        ficha = _ficha(utms=["gclid=abc123"], origem_trafego=[])
        resultado = AnalistaTrafego().analisar(ficha)
        assert "busca paga" in [item["origem"] for item in resultado.origens]

    def test_lacunas_sao_declaradas(self) -> None:
        resultado = AnalistaTrafego().analisar(_ficha())
        texto = " ".join(resultado.lacunas).lower()
        assert "gerenciador de anúncios" in texto
        assert "indisponível" in texto

    def test_sem_cliente_llm_usa_a_camada_deterministica(self) -> None:
        resultado = asyncio.run(AnalistaTrafego().analisar_com_llm(_ficha()))
        assert resultado.origem_deterministica is True
        assert resultado.origens
        assert any("determinística" in linha for linha in resultado.linhas)

    def test_llm_organiza_sem_inventar_origem(self) -> None:
        cliente = ClienteFalso({
            "origens": [{"origem": "social", "evidencia": "utm_source=facebook", "fonte": "utm"}],
            "sinais": [{"sinal": "pixel", "indica": "rastreamento", "fonte": "html"}],
            "utms": ["utm_source=facebook"],
            "lacunas": ["gasto: indisponível"],
        })
        resultado = asyncio.run(AnalistaTrafego(cliente).analisar_com_llm(_ficha()))
        assert resultado.origem_deterministica is False
        assert len(cliente.chamadas) == 1
        assert resultado.lacunas

    def test_llm_quebrado_cai_no_deterministico(self) -> None:
        cliente = ClienteFalso(erro=RuntimeError("ollama fora"))
        resultado = asyncio.run(AnalistaTrafego(cliente).analisar_com_llm(_ficha()))
        assert resultado.origem_deterministica is True
        assert resultado.origens
        assert any("indisponível" in linha for linha in resultado.linhas)


# ===================================================================== red team

class TestRedTeam:
    def test_aponta_risco_de_rastreamento_sem_pixel(self) -> None:
        ficha = _ficha(pixels=[], tags=[])
        resultado = RedTeam().revisar(ficha)
        tipos = [risco.tipo for risco in resultado.riscos]
        assert "rastreamento" in tipos

    def test_aponta_politica_de_anuncios_com_aviso_legal(self) -> None:
        resultado = RedTeam().revisar(_ficha())
        tipos = [risco.tipo for risco in resultado.riscos]
        assert "política de anúncios" in tipos

    def test_aponta_saturacao_com_muitos_sinais(self) -> None:
        ficha = _ficha(sinais_escala=[{"sinal": f"s{i}", "indica": "x", "fonte": "html"} for i in range(5)])
        resultado = RedTeam().revisar(ficha)
        assert "saturação" in [risco.tipo for risco in resultado.riscos]

    def test_invalidadores_sao_listados(self) -> None:
        resultado = RedTeam().revisar(_ficha())
        assert len(resultado.invalidadores) >= 4
        assert any("CPA alvo" in item for item in resultado.invalidadores)

    def test_somente_avisa_nunca_bloqueia(self) -> None:
        resultado = RedTeam().revisar(_ficha())
        assert any("só avisa" in linha for linha in resultado.linhas)

    def test_fragilidade_de_preco_ausente(self) -> None:
        ficha = _ficha(preco=MEDIDOR.indisponivel(fonte="página"))
        resultado = RedTeam().revisar(ficha)
        assert any("Nenhum preço visível" in risco.descricao for risco in resultado.riscos)

    def test_llm_aplicado_marca_no_resultado(self) -> None:
        cliente = ClienteFalso({
            "riscos": [{
                "tipo": "concorrência",
                "nivel": "medio",
                "descricao": "vários operadores no mesmo nicho",
                "o_que_verificar": "check de concorrência",
            }],
            "fragilidades": ["pouca diferenciação"],
            "invalidadores": ["preço cair abaixo do CPA"],
            "avisos_legais": [],
            "conclusao": "robustez média",
        })
        resultado = asyncio.run(RedTeam(cliente).revisar_com_llm(_ficha()))
        assert resultado.llm_aplicado is True
        assert resultado.conclusao == "robustez média"
        assert any(risco.tipo == "concorrência" for risco in resultado.riscos)

    def test_llm_quebrado_cai_no_deterministico(self) -> None:
        cliente = ClienteFalso(erro=RuntimeError("ollama fora"))
        resultado = asyncio.run(RedTeam(cliente).revisar_com_llm(_ficha()))
        assert resultado.llm_aplicado is False
        assert resultado.riscos

    def test_resultado_serializa(self) -> None:
        dados = RedTeam().revisar(_ficha()).to_dict()
        assert "riscos" in dados
        assert "invalidadores" in dados
        assert isinstance(dados["riscos"], list)


# ===================================================================== estrategista

class TestEstrategista:
    def test_plano_tem_oito_campos(self) -> None:
        resultado = Estrategista().planejar(_ficha())
        assert resultado.angulo
        assert resultado.promessa
        assert resultado.estrutura_oferta
        assert resultado.funil
        assert resultado.stack_sugerida
        assert resultado.plano_7_dias
        assert resultado.metricas_decisao
        assert resultado.criterio_parada

    def test_plano_tem_decisao_nos_dias_2_4_e_7(self) -> None:
        resultado = Estrategista().planejar(_ficha())
        texto = " ".join(resultado.plano_7_dias)
        assert "Dia 2" in texto
        assert "Dia 4" in texto
        assert "Dia 7" in texto

    def test_limite_diario_usa_o_pocket_cap(self) -> None:
        resultado = Estrategista().planejar(_ficha(), pocket_cap=140.0)
        texto = " ".join(resultado.plano_7_dias)
        assert "20.00" in texto  # 140 / 7

    def test_toda_tatica_e_hipotese_sem_busca(self) -> None:
        resultado = Estrategista().planejar(_ficha())
        assert resultado.taticas
        for tatica in resultado.taticas:
            assert tatica.e_hipotese
            assert tatica.fonte == ROTULO_HIPOTESE

    def test_tatica_na_relatorio_marca_a_origem(self) -> None:
        resultado = Estrategista().planejar(_ficha())
        texto = "\n".join(resultado.para_relatorio())
        assert f"[{ROTULO_HIPOTESE}]" in texto

    def test_rotulo_de_hipotese_nao_sai_duplicado(self) -> None:
        # O LLM às vezes escreve "[hipótese]" no fim da frase; o relatório
        # já coloca o rótulo uma vez.
        cliente = ClienteFalso({
            "angulo": "ângulo",
            "promessa": "promessa",
            "estrutura_oferta": [],
            "funil": [],
            "stack_sugerida": [],
            "plano_7_dias": [],
            "metricas_decisao": [],
            "criterio_parada": [],
            "hipoteses": ["tática vinda do llm [hipótese]"],
        })
        resultado = asyncio.run(Estrategista(cliente).planejar_com_llm(_ficha()))
        texto = "\n".join(resultado.para_relatorio())
        assert "[hipótese] [hipótese]" not in texto
        assert texto.count("[hipótese]") >= 1

    def test_angulo_sem_prova_social_diz_indisponivel(self) -> None:
        ficha = _ficha(
            prova_social=MEDIDOR.texto_indisponivel(fonte="página"),
            urgencia=MEDIDOR.texto_indisponivel(fonte="página"),
            garantia=MEDIDOR.texto_indisponivel(fonte="página"),
        )
        resultado = Estrategista().planejar(ficha)
        assert "indisponível" in resultado.angulo.lower()

    def test_llm_aplicado_marca_no_resultado(self) -> None:
        cliente = ClienteFalso({
            "angulo": "ângulo novo",
            "promessa": "promessa nova",
            "estrutura_oferta": ["dor", "promessa"],
            "funil": ["tráfego", "checkout"],
            "stack_sugerida": ["Meta Ads"],
            "plano_7_dias": ["dia 1"],
            "metricas_decisao": ["CPA"],
            "criterio_parada": ["cota do bolso"],
            "hipoteses": ["tática vinda do llm"],
        })
        resultado = asyncio.run(Estrategista(cliente).planejar_com_llm(_ficha()))
        assert resultado.llm_aplicado is True
        assert resultado.angulo == "ângulo novo"
        assert any("tática vinda do llm" in t.descricao for t in resultado.taticas)

    def test_llm_quebrado_cai_no_deterministico(self) -> None:
        cliente = ClienteFalso(erro=RuntimeError("ollama fora"))
        resultado = asyncio.run(Estrategista(cliente).planejar_com_llm(_ficha()))
        assert resultado.llm_aplicado is False
        assert resultado.plano_7_dias

    def test_resultado_serializa(self) -> None:
        dados: dict[str, Any] = Estrategista().planejar(_ficha()).to_dict()
        assert "taticas" in dados
        assert "plano_7_dias" in dados
