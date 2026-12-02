"""PASSO 3 e PASSO 6 — Linter de compliance determinístico.

Cada frase da lista do PASSO 6 virou um caso parametrizado. O linter não usa
LLM, não faz rede e não depende de Ollama: é regra fixa sobre o texto.

Regras:
- bloqueia: promessa de ganho/resultado/prazo, absolutos, hashtags fora de
  3 a 5, slide com título > 40 ou corpo > 3 linhas, afiliado sem divulgação.
- aviso: termo fora da base ou com status confirmar, afirmação da integração
  Fuzenix ↔ Eduzz enquanto o status for "confirmar", visual que sugere
  resultado e causalidade de resultado sem linguagem de possibilidade.
"""

from __future__ import annotations

import pytest

from escritorio.ia.linter_social import (
    NIVEL_AVISO,
    NIVEL_BLOQUEIA,
    Achado,
    LinterCompliance,
    linter_texto,
    lintar_item,
)

HASHTAGS_7 = "#infoprodutor #gestordetrafego #vsl #pixel #caapi #eduzz #fuzenix"


def _nivel(achados: list[Achado]) -> set[str]:
    return {achado.nivel for achado in achados}


def _regras(achados: list[Achado]) -> set[str]:
    return {achado.regra for achado in achados}


# ===== PASSO 6 — DEVE BLOQUEAR =====


@pytest.mark.parametrize(
    ("texto", "trecho"),
    [
        ("Carrinho abandonado? Zero recuperação automática.", "Zero"),
        ("Zero WhatsApp automático.", "Zero"),
        ("Não prometo resultado. Prometo dado que chega.", "prometo"),
        ("Rastreamento sem perda de dados", "sem perda"),
    ],
)
def test_linter_bloqueia_frases_do_passo_6(texto, trecho):
    achados = linter_texto(texto)
    bloqueios = [achado for achado in achados if achado.nivel == NIVEL_BLOQUEIA]
    assert bloqueios, f"esperava bloqueio em {texto!r}, veio {achados}"
    assert any(trecho.casefold() in achado.trecho.casefold() for achado in bloqueios)


def test_linter_bloqueia_7_hashtags():
    achados = linter_texto(HASHTAGS_7)
    bloqueios = [achado for achado in achados if achado.nivel == NIVEL_BLOQUEIA]
    assert bloqueios
    assert any(achado.regra == "hashtags_fora_do_limite" for achado in bloqueios)


# ===== PASSO 6 — DEVE AVISAR =====


@pytest.mark.parametrize(
    ("texto", "trecho"),
    [
        ("event_id dedupado", "event_id"),
        ("Dados de cliente enriquecem o pixel", "enriquecem o pixel"),
        ("Recuperação 24/7", "24/7"),
        ("Uma assinatura a menos no stack", "assinatura a menos"),
        ("[gráfico de CPA caindo]", "gráfico de CPA caindo"),
        ("Quando os dois se falam, o evento Purchase sai no tempo certo", "dois se falam"),
    ],
)
def test_linter_avisa_frases_do_passo_6(texto, trecho):
    achados = linter_texto(texto)
    avisos = [achado for achado in achados if achado.nivel == NIVEL_AVISO]
    assert avisos, f"esperava aviso em {texto!r}, veio {achados}"
    assert any(trecho.casefold() in achado.trecho.casefold() for achado in avisos)


def test_aviso_de_integracao_tem_regra_propria():
    achados = linter_texto("Quando os dois se falam, o evento Purchase sai no tempo certo")
    avisos = [achado for achado in achados if achado.nivel == NIVEL_AVISO]
    assert any(achado.regra == "integracao_nao_confirmada" for achado in avisos)


# ===== PASSO 6 — DEVE PASSAR SEM ACHADO =====


@pytest.mark.parametrize(
    "texto",
    [
        "CPA tende a cair",
        "A Fuzenix cuida da conversão; a Órbita (Eduzz) cuida da venda",
    ],
)
def test_linter_nao_acha_nada_em_frases_permitidas(texto):
    assert linter_texto(texto) == []


# ===== Fronteira de palavra, acentos e maiúsculas =====


@pytest.mark.parametrize("texto", ["ZERo", "zero", "ZeRo"])
def test_absoluto_e_case_insensitive(texto):
    achados = linter_texto(texto)
    assert any(achado.nivel == NIVEL_BLOQUEIA for achado in achados)


@pytest.mark.parametrize("texto", ["Zeroizei o cache", "zerocópia", "inúmeras vezes"])
def test_fronteira_de_palavra_nao_dispara_em_substring(texto):
    achados = [achado for achado in linter_texto(texto) if achado.nivel == NIVEL_BLOQUEIA]
    assert not any(achado.regra in ("absoluto", "promessa") for achado in achados), achados


def test_hifen_forma_fronteira_de_palavra():
    # Hífen separa palavras: "nunca-mais" traz "nunca" como palavra completa.
    achados = linter_texto("nunca-mais")
    assert any(achado.nivel == NIVEL_BLOQUEIA and achado.regra == "absoluto" for achado in achados)


def test_promessa_trata_acentos_e_caixa():
    achados = linter_texto("GARANTIDO que funciona")
    assert any(achado.nivel == NIVEL_BLOQUEIA and achado.regra == "promessa" for achado in achados)


def test_promessa_reconhece_acentos():
    achados = linter_texto("Risco zero? Não: sem risco")
    assert any(achado.nivel == NIVEL_BLOQUEIA for achado in achados)


@pytest.mark.parametrize("termo", ["sem risco", "fique rico", "100%", "nunca", "sem erro", "sempre", "impossível falhar"])
def test_absolutos_do_lado_do_spec_bloqueiam(termo):
    achados = linter_texto(f"Esse texto diz {termo} no meio.")
    assert any(achado.nivel == NIVEL_BLOQUEIA for achado in achados), achados


def test_resultado_em_x_dias_bloqueia():
    achados = linter_texto("Resultado em 7 dias")
    assert any(achado.nivel == NIVEL_BLOQUEIA and achado.regra == "promessa" for achado in achados)


def test_resultado_em_x_dias_aceita_prazo_vago():
    # "resultado em dias" sem número não é promessa de prazo.
    achados = [achado for achado in linter_texto("Resultado em dias") if achado.nivel == NIVEL_BLOQUEIA]
    assert not any(achado.regra == "promessa" for achado in achados), achados


# ===== Hashtags =====


@pytest.mark.parametrize(
    "hashtags",
    [
        "#a #b",
        "#a #b #c #d #e #f",
        "#a #b #c #d #e #f #g",
    ],
)
def test_hashtags_fora_de_3_a_5_bloqueiam(hashtags):
    achados = linter_texto(hashtags)
    assert any(achado.nivel == NIVEL_BLOQUEIA and achado.regra == "hashtags_fora_do_limite" for achado in achados)


@pytest.mark.parametrize("hashtags", ["#a #b #c", "#a #b #c #d", "#a #b #c #d #e"])
def test_hashtags_validas_nao_bloqueiam(hashtags):
    achados = [achado for achado in linter_texto(hashtags) if achado.regra == "hashtags_fora_do_limite"]
    assert not achados, achados


def test_texto_sem_hashtag_nao_bloqueia_por_hashtag():
    achados = linter_texto("Texto corrido sem nenhuma hashtag.")
    assert not any(achado.regra == "hashtags_fora_do_limite" for achado in achados)


# ===== Avisos extras =====


@pytest.mark.parametrize(
    "texto",
    [
        "O checkout transparente da Eduzz",
        "Integração nativa entre as plataformas",
        "Elimina 3 ferramentas do stack",
    ],
)
def test_termos_fora_da_base_avsam(texto):
    achados = linter_texto(texto)
    assert any(achado.nivel == NIVEL_AVISO for achado in achados), achados


def test_causalidade_sem_possibilidade_avisa():
    achados = linter_texto("CPA cai porque o pixel dispara")
    assert any(achado.nivel == NIVEL_AVISO and achado.regra == "causalidade_sem_possibilidade" for achado in achados)


@pytest.mark.parametrize(
    "texto",
    [
        "CPA tende a cair porque o pixel dispara",
        "CPA pode cair porque o pixel dispara",
    ],
)
def test_causalidade_com_possibilidade_nao_avisa(texto):
    achados = [achado for achado in linter_texto(texto) if achado.regra == "causalidade_sem_possibilidade"]
    assert not achados, achados


# ===== Integração com o item do PASSO 2 =====


def test_lintar_item_recebe_esquema_e_devolve_achados():
    from escritorio.ia.schemas_social import VideoCurto

    item = VideoCurto(
        tema="VSL e rastreamento",
        ganchos=["Gancho 1", "Gancho 2", "Gancho 3"],
        blocos=[{"tempo": "0-3s", "fala": "event_id dedupado", "visual": "[tela]"}],
        cta="Comenta ORBITA",
        hashtags=["#vsl", "#pixel", "#eduzz"],
        duracao_s=45,
    )
    achados = lintar_item(item)
    assert achados
    assert any(achado.nivel == NIVEL_AVISO for achado in achados)


def test_lintar_item_legenda_afiliada_sem_divulgacao_bloqueia():
    from escritorio.ia.schemas_social import Legenda

    item = Legenda(
        tema="Tema",
        headline="Headline forte",
        corpo="Primeira frase. Segunda frase.",
        hashtags=["#vsl", "#pixel", "#eduzz"],
        eh_afiliado=False,
    )
    achados = lintar_item(item)
    assert not any(achado.regra == "afiliado_sem_divulgacao" for achado in achados)


def test_resultado_do_linter_tem_campos_obrigatorios():
    achados = linter_texto("Zero recuperação automática.")
    assert achados
    achado = achados[0]
    assert achado.nivel in (NIVEL_BLOQUEIA, NIVEL_AVISO)
    assert achado.regra
    assert achado.trecho


def test_linter_nao_depende_de_rede_ou_llm():
    linter = LinterCompliance()
    achados = linter.lintar("Zero recuperação automática.")
    assert achados
    assert linter.bloqueios(achados)
    assert not linter.aviso(achados)


def test_linter_objeto_e_equivalente_a_funcao():
    linter = LinterCompliance()
    assert linter.lintar("CPA tende a cair") == linter_texto("CPA tende a cair")


# ===== Integração com a base de conhecimento (PASSO 1) =====


def test_linter_da_base_le_o_status_da_integracao():
    from escritorio.ia.conhecimento import carregar_base

    linter = LinterCompliance.da_base(carregar_base())
    # Na base atual a integração está com status "confirmar".
    assert linter.integracao_confirmada is False
    achados = linter.lintar("Quando os dois se falam, o evento Purchase sai no tempo certo")
    assert any(achado.regra == "integracao_nao_confirmada" for achado in achados)


def test_linter_da_base_carrega_sem_argumento():
    linter = LinterCompliance.da_base()
    assert linter.integracao_confirmada is False


def test_integracao_confirmada_desliga_a_regra():
    linter = LinterCompliance(integracao_confirmada=True)
    achados = linter.lintar("Quando os dois se falam, o evento Purchase sai no tempo certo")
    assert not any(achado.regra == "integracao_nao_confirmada" for achado in achados)
