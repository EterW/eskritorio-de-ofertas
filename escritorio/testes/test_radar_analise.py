"""Radar — extrator de produto, classificador, agrupamento, fórmulas e classes do ranking."""

from __future__ import annotations

from datetime import date, timedelta

import pytest

from escritorio.orquestrador.radar_analise import (
    CAT_ACESSO,
    CAT_COBRANCA,
    CAT_ENGANOSA,
    CAT_NAO_ENTREGUE,
    CAT_OUTROS,
    CAT_QUALIDADE,
    CAT_REEMBOLSO,
    CAT_SUPORTE,
    CLASSE_ALERTA,
    CLASSE_INSUFICIENTE,
    CLASSE_OBSERVAR,
    CLASSE_OPORTUNIDADE,
    PesosRanking,
    Reclamacao,
    agrupar_produtos,
    classificar,
    extrair_produto,
    rankear,
)

HOJE = date(2026, 12, 2)


@pytest.mark.parametrize(("titulo", "produto"), [
    ("Curso Método Turbo: acesso não liberado após pagamento", "Método Turbo"),
    ("Método Turbo sem acesso ao conteúdo", "Método Turbo"),
    ("Mentoria Renda Extra: reembolso negado", "Renda Extra"),
    ("Ebook Dieta 21 Dias é propaganda enganosa", "Dieta 21 Dias"),
    ("Cobrança duplicada no cartão", ""),
    ("Hotmart Club Pro - não consigo entrar", "Club Pro"),
])
def test_extrator_por_regras(titulo: str, produto: str) -> None:
    assert extrair_produto(titulo, "Hotmart") == produto


def test_llm_so_desempata_quando_regra_nao_acha() -> None:
    chamados: list[str] = []

    def llm(titulo: str) -> str:
        chamados.append(titulo)
        return "Produto X"

    assert extrair_produto("Método Turbo sem acesso", "", llm) == "Método Turbo"
    assert chamados == []
    assert extrair_produto("cobrança duplicada no cartão", "", llm) == "Produto X"


def test_llm_fora_do_ar_nao_derruba() -> None:
    def quebra(titulo: str) -> str:
        raise ConnectionError("ollama off")

    assert extrair_produto("cobrança duplicada", "", quebra) == ""


@pytest.mark.parametrize(("titulo", "categoria"), [
    ("Acesso não liberado", CAT_ACESSO),
    ("Reembolso negado dentro da garantia", CAT_REEMBOLSO),
    ("Cobrança duplicada no cartão", CAT_COBRANCA),
    ("Produto não entregue", CAT_NAO_ENTREGUE),
    ("Isso é golpe, propaganda enganosa", CAT_ENGANOSA),
    ("Conteúdo de péssima qualidade", CAT_QUALIDADE),
    ("Suporte não responde", CAT_SUPORTE),
    ("Dúvida sobre o certificado", CAT_OUTROS),
])
def test_classificador(titulo: str, categoria: str) -> None:
    assert classificar(titulo) == categoria


def test_agrupa_grafias_parecidas() -> None:
    mapa = agrupar_produtos(["Método Turbo", "Metodo Turbo", "método turbo", "Renda Extra"])
    assert mapa["Metodo Turbo"] == mapa["método turbo"] == mapa["Método Turbo"]
    assert mapa["Renda Extra"] == "Renda Extra"


def _r(produto: str, dias: int, categoria: str = CAT_QUALIDADE, plataforma: str = "Hotmart") -> Reclamacao:
    return Reclamacao(plataforma, f"{produto}: x", produto, categoria, HOJE - timedelta(days=dias), "", "")


def test_formulas_e_etiquetas() -> None:
    lista = [_r("A", 0), _r("A", 1), _r("A", 2), _r("A", 2, plataforma="Kiwify"), _r("A", 4)]
    item = rankear(lista, HOJE)[0]
    assert item.volume_3d.valor == 4 and item.volume_3d.origem == "medido"
    assert item.volume_7d.valor == 5
    assert item.crescimento.valor == 300.0 and item.crescimento.origem == "estimado"  # (4 - 1) / 1
    assert item.plataformas == ["Hotmart", "Kiwify"]
    pesos = PesosRanking()
    esperado = (pesos.peso_volume * 5 / 20 + pesos.peso_crescimento * 1 + pesos.peso_plataformas * 2 / 3
                + pesos.peso_gravidade * 1)
    assert item.nota.valor == round(esperado, 1) and item.nota.origem == "estimado"


def test_classes() -> None:
    oportunidade = [_r("Op", d % 3, plataforma=p) for d in range(12) for p in ("Hotmart", "Kiwify", "Eduzz")]
    alerta = [_r("Al", 0, CAT_COBRANCA), _r("Al", 1, CAT_ACESSO), _r("Al", 2, CAT_QUALIDADE)]
    pouco = [_r("Po", 0)]
    observar = [_r("Ob", 5), _r("Ob", 5), _r("Ob", 6), _r("Ob", 5)]
    classes = {i.produto: i.classe for i in rankear(oportunidade + alerta + pouco + observar, HOJE)}
    assert classes == {"Op": CLASSE_OPORTUNIDADE, "Al": CLASSE_ALERTA, "Po": CLASSE_INSUFICIENTE,
                       "Ob": CLASSE_OBSERVAR}


def test_sem_produto_e_sempre_dados_insuficientes() -> None:
    itens = rankear([_r("", 0), _r("", 1), _r("", 2), _r("", 0)], HOJE)
    assert itens[0].classe == CLASSE_INSUFICIENTE
