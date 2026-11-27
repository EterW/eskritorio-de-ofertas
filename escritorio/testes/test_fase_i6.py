"""Fase I6: procedimentos de marketing do goose-skills (regras e contas, sem IA, sem rede)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pygame
import pytest

from escritorio.orquestrador import agents as ag
from escritorio.orquestrador.procedimentos import (
    calcular_margem,
    checar_promessas,
    conta_campanha,
    interpretar_procedimento,
    leitura_semanal,
    margem_da_oferta,
)
from escritorio.orquestrador.squads import MotorSquads, escolher_modelo

OFERTA = {"name": "Mentoria carreira", "score": 89, "price": 223.12, "commission": 66.94, "simulada": True}


# ===================================================================== checagem

@pytest.mark.parametrize("texto,tipo", [
    ("Você está acima do peso?", "atributo pessoal (Meta)"),
    ("Perca 10 kg sem academia", "emagrecimento com prazo"),
    ("Renda garantida todo mês", "dinheiro garantido"),
    ("Veja o antes e depois", "antes e depois"),
    ("Clique no play e descubra", "interface falsa"),
    ("Clinicamente comprovado", "certificação / clínico"),
    ("O melhor curso do Brasil", "superlativo / comparação"),
    ("Últimas vagas!", "urgência"),
    ("COMPRE AGORA ANTES QUE ACABE", "caixa alta"),
])
def test_checagem_pega_cada_tipo_de_risco(texto, tipo):
    assert tipo in [a.tipo for a in checar_promessas(texto).alertas]


def test_texto_honesto_passa_e_situacao_nao_e_atributo():
    c = checar_promessas("Para quem quer mudar de carreira com um plano passo a passo.\nToque em Saiba mais.")
    assert c.alertas == [] and c.veredito == "PODE SEGUIR"


def test_veredito_e_sem_alerta_duplicado_na_mesma_palavra():
    c = checar_promessas("Renda garantida de R$ 500 por dia")
    assert c.veredito == "NÃO PUBLICAR COMO ESTÁ"
    assert [a.tipo for a in c.alertas].count("garantia absoluta") == 0   # já coberta pelo alerta alto
    assert any(a.trecho == "R$ 500" for a in c.alertas)
    assert "Não é aconselhamento jurídico" in c.texto()


# ===================================================================== margem e campanha

def test_margem_afiliado():
    m = calcular_margem(preco=223.12, comissao=66.94, cpa=40)
    assert m.cpa_maximo == pytest.approx(66.94)
    assert m.roas_minimo == pytest.approx(223.12 / 66.94)
    assert m.lucro_por_venda == pytest.approx(26.94)


def test_margem_produto_com_formula_a_mostra():
    m = calcular_margem(preco=97, custo=30, frete=15, taxa_plataforma=12, taxa_pagamento=5, imposto=6, cpa=25)
    assert m.lucro_antes_anuncio == pytest.approx(97 - 30 - 15 - 97 * 0.23)
    assert m.lucro_por_venda == pytest.approx(m.lucro_antes_anuncio - 25)
    assert any("Preço R$ 97,00" in linha for linha in m.linhas)


def test_margem_desconhecida_nunca_vira_lucro():
    m = calcular_margem(preco=97)
    assert m.lucro_antes_anuncio is None and any("desconhecido" in linha for linha in m.linhas)
    sem = calcular_margem(preco=50, custo=60)
    assert sem.roas_minimo is None and any("prejuízo" in linha for linha in sem.linhas)
    assert margem_da_oferta({"name": "x", "price": 10}) is None


def test_conta_campanha_cenarios_e_meta_que_nao_cabe():
    c = conta_campanha(orcamento=150, cpa=30, lucro_por_venda=66.94, meta_vendas=8)
    assert c.vendas_esperadas == pytest.approx(5.0)
    assert c.lucro_esperado == pytest.approx(5 * 66.94 - 150)
    assert c.cabe is False and any("NÃO cabe" in linha for linha in c.linhas)
    assert any(linha.startswith("conservador") for linha in c.linhas)
    suposta = conta_campanha(orcamento=150)
    assert any("suposição" in linha for linha in suposta.linhas)


# ===================================================================== leitura semanal

def _m(anuncio, gasto, compras, receita, dias=1, impressoes=1000, cliques=20):
    return SimpleNamespace(data=datetime.now(timezone.utc) - timedelta(days=dias), anuncio=anuncio, conjunto="",
                           campanha="c", gasto=gasto, compras=compras, receita=receita, impressoes=impressoes,
                           cliques=cliques)


def test_leitura_semanal_escala_pausa_e_espera():
    metricas = [_m("Vencedor", 200, 5, 600), _m("Perdedor", 180, 1, 60), _m("Novo", 40, 1, 100),
                _m("Antigo", 500, 10, 2000, dias=20)]
    r = leitura_semanal(metricas, cpa_alvo=50, roas_alvo=2)
    assert [a.anuncio for a in r["escalar"]] == ["Vencedor"]
    assert [a.anuncio for a in r["pausar"]] == ["Perdedor"]
    assert [a.anuncio for a in r["cedo"]] == ["Novo"]        # gastou menos que 3× o CPA alvo
    assert "Antigo" not in r["texto"]                         # fora dos 7 dias
    assert "Vencedor" in r["texto"] and "PRÓXIMOS PASSOS" in r["texto"]


def test_leitura_semanal_sem_dados_e_sem_vencedor():
    assert "Importe o CSV" in leitura_semanal([])["texto"]
    r = leitura_semanal([_m("A", 20, 0, 0)], cpa_alvo=50)
    assert "Nenhum vencedor" in r["texto"]


def test_comandos():
    assert interpretar_procedimento("/checar Perca 10 kg") == ("checar", "Perca 10 kg")
    assert isinstance(interpretar_procedimento("/checar"), str)
    assert interpretar_procedimento("/margem preço=97 custo=30,5 taxa=12%") == (
        "margem", {"preco": 97.0, "custo": 30.5, "taxa": 12.0})
    assert interpretar_procedimento("/campanha orcamento=R$ 1.200,50 meta=5") == (
        "campanha", {"orcamento": 1200.5, "meta": 5.0})
    assert interpretar_procedimento("/semanal") == ("semanal", None)
    assert interpretar_procedimento("/squad x") is None


# ===================================================================== squads usam os procedimentos

@pytest.fixture(autouse=True)
def _equipe_original():
    ag.restaurar_equipe_base()
    yield
    ag.restaurar_equipe_base()


def test_revisao_recebe_checagem_e_numeros_reais_da_conta_passam():
    m = MotorSquads()
    s = m.criar("validar se a oferta vale a pena", list(ag.AGENT_POSITIONS))
    assert s.modelo == "pesquisa"
    margem = next(e for e in s.etapas if e.manual == "dados")
    s.indice = s.etapas.index(margem)
    _, prompt = m.prompt_etapa(s, margem, OFERTA)
    assert "CONTA AUTOMÁTICA" in prompt and "66,94" in prompt

    async def ia(sistema, p):
        return "CPA máximo para empatar: R$ 66,94\nROAS mínimo 3,33\nInventado: lucro de R$ 900 por dia"

    s.estado = "rodando"
    asyncio.run(m.avancar(s, ia, OFERTA, {"89"}))
    assert "R$ 66,94" in margem.saida and "3,33" in margem.saida   # veio da conta: passa
    assert "900" not in margem.saida and margem.removidas == 1        # inventado: cortado


def test_revisao_ganha_selo_da_checagem():
    m = MotorSquads()
    s = m.criar("anúncios", list(ag.AGENT_POSITIONS))
    copy = next(e for e in s.etapas if e.id == "copy")
    copy.saida, copy.estado = "Você está acima do peso? Perca 10 kg!", "feita"
    rev = next(e for e in s.etapas if e.id == "revisao")
    s.indice = s.etapas.index(rev)
    _, prompt = m.prompt_etapa(s, rev, OFERTA)
    assert "CHECAGEM AUTOMÁTICA" in prompt and "atributo pessoal" in prompt

    async def ia(sistema, p):
        return "Versão final: Para quem quer uma rotina mais leve. Toque em Saiba mais."

    s.estado = "rodando"
    asyncio.run(m.avancar(s, ia, OFERTA, {"89"}))
    assert "Checagem automática da versão final" in rev.saida and "PODE SEGUIR" in rev.saida


def test_squad_de_campanha_le_o_orcamento_do_pedido():
    assert escolher_modelo("plano de campanha com orçamento de 300").id == "campanha"
    m = MotorSquads()
    s = m.criar("plano de campanha com orçamento de 300 reais", list(ag.AGENT_POSITIONS))
    eco = s.etapas[0]
    _, prompt = m.prompt_etapa(s, eco, OFERTA)
    assert "Orçamento: R$ 300,00" in prompt and "66,94" in prompt


# ===================================================================== tela

def test_procedimento_abre_relatorio_e_fecha_com_clique_fora(tmp_path):
    from escritorio.ui import tema
    from escritorio.ui.app import OfficeApp
    from escritorio.ui.barra import RESULTADO_RECT, ajuda_cabe, draw_resultado

    pygame.init()
    fake = SimpleNamespace(
        snapshot={"pipeline": {"offers": [{**OFERTA, "name": "[SIMULADO] Mentoria carreira"}]}},
        messages=[], settings=SimpleNamespace(reports_dir=tmp_path),
        repository=SimpleNamespace(get_ad_metrics_for_analysis=lambda days=8: [_m("Vencedor", 200, 5, 600)]),
        resultado=None, quadro=tema.Quadro(), estado_painel=SimpleNamespace(menu_ia=False, linha_tempo=False),
    )
    fake._melhor_oferta = lambda: OfficeApp._melhor_oferta(fake)
    OfficeApp._rodar_procedimento(fake, "margem", {})
    assert "SIMULADA" in fake.resultado[0] and "66,94" in fake.resultado[1]
    OfficeApp._rodar_procedimento(fake, "semanal", None)
    assert (tmp_path / f"semanal_{datetime.now():%Y-%m-%d}.md").exists()
    OfficeApp._rodar_procedimento(fake, "checar", "Perca 10 kg em 30 dias")
    assert "NÃO PUBLICAR" in fake.messages[-1]["content"]
    sup = pygame.Surface((tema.LARGURA, tema.ALTURA))
    draw_resultado(sup, fake.quadro, *fake.resultado)
    OfficeApp._clique_no_painel(fake, (RESULTADO_RECT.right + 30, RESULTADO_RECT.bottom + 5))
    assert fake.resultado is None
    assert ajuda_cabe()


def test_valores_grandes_mantem_milhar_e_decimal_no_formato_brasileiro():
    c = conta_campanha(orcamento=12000, cpa=1500, lucro_por_venda=2000, meta_vendas=10)
    texto = c.texto()
    assert "R$ 1.500,00 → 8,0 venda(s)" in texto
    assert "R$ 1,500" not in texto and "R$ 12,000" not in texto
    r = leitura_semanal([_m("A", 200, 5, 600)], cpa_alvo=50)
    assert r["texto"].rstrip().endswith("CPA alvo.")
