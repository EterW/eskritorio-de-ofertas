"""Testes para importador de métricas, analista e CRM."""

from __future__ import annotations

from pathlib import Path

import pytest

from escritorio.dados.models import AdMetric, Interacao
from escritorio.dados.repository import Repository
from escritorio.metricas.importador import parse_meta_ads_csv, make_row_hash, parse_br_number, parse_date
from escritorio.metricas.analista import diagnosticar_anuncio, gerar_resumo_analista
from escritorio.crm.comandos import processar_comando_crm
from escritorio.dados.database import create_database
from escritorio.config.settings import Settings


@pytest.fixture()
def test_settings(tmp_path: Path) -> Settings:
    data_dir = tmp_path / "dados"
    reports_dir = tmp_path / "relatorios"
    assets_dir = tmp_path / "assets"
    settings_file = Path(__file__).resolve().parents[1] / "config" / "settings.json"
    return Settings(
        project_dir=tmp_path,
        data_dir=data_dir,
        reports_dir=reports_dir,
        assets_dir=assets_dir,
        db_path=data_dir / "teste.db",
        log_path=data_dir / "logs" / "teste.log",
        settings_file=settings_file,
        ollama_host="http://127.0.0.1:11434",
        ollama_url="http://127.0.0.1:11434/api",
        ollama_timeout_seconds=1.0,
        window_width=1280,
        window_height=800,
        min_scale=0.75,
        max_scale=1.5,
        default_scale=1.0,
        monthly_goal=2000.0,
        pocket_cap=150.0,
        simulation_enabled=True,
        log_level="INFO",
        meta_access_token="",
        hotmart_client_id="",
        hotmart_client_secret="",
        serpapi_key="",
        meta_graph_version="v27.0",
        coletores_publicos_habilitados=False,
        coleta_intervalo_min=30,
        coleta_intervalo_max=60,
        agentes_reais_habilitados=False,
        # FASE 1
        groq_api_key="",
        cloudflare_account_id="",
        cloudflare_api_token="",
        groq_modelo="llama-3.3-70b-versatile",
        cloudflare_modelo="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
        ia_modo="automatico",
        ia_ordem=["groq", "cloudflare", "claude_code", "ollama"],
        ia_provedores_habilitados=["ollama"],
        manual_com_rede_de_seguranca=False,
        ia_saldos={
            "groq": {"unidade": "requisicoes", "saldo_inicial": 14400, "periodo_reset": "diario", "hora_reset": "00:00", "limiar_troca": {"valor": 5, "tipo": "unidades"}},
            "cloudflare": {"unidade": "neurons", "saldo_inicial": 10000, "periodo_reset": "diario", "hora_reset": "00:00", "limiar_troca": {"valor": 5, "tipo": "unidades"}},
            "claude_code": {"unidade": "requisicoes", "saldo_inicial": 200, "periodo_reset": "diario", "hora_reset": "00:00", "limiar_troca": {"valor": 5, "tipo": "unidades"}},
        },
        claude_code_max_por_hora=30,
        claude_code_max_por_dia=200,
        roteamento_ia={
            "chat_diretor": ["groq", "cloudflare", "claude_code", "ollama"],
            "copy_criativo": ["groq", "cloudflare", "claude_code", "ollama"],
            "classificacao": ["groq", "cloudflare", "ollama"],
            "conversa_ambiente": ["ollama"],
            "ata_reuniao": ["groq", "cloudflare", "ollama"],
            "dados_sensiveis": ["ollama"],
        },
    )


@pytest.fixture()
def test_repository(test_settings: Settings) -> Repository:
    engine = create_database(test_settings.db_path)
    return Repository(engine)


# ===== TESTES IMPORTADOR =====

def test_parse_br_number():
    """Testa conversão de números brasileiros e americanos."""
    assert parse_br_number("1.234,56") == 1234.56
    assert parse_br_number("1,234.56") == 1234.56
    assert parse_br_number("1234,56") == 1234.56
    assert parse_br_number("1,234") == 1234.0  # separador de milhar US
    assert parse_br_number("1.234") == 1234.0  # separador de milhar BR (3 dígitos)
    assert parse_br_number("R$ 1.234,56") == 1234.56
    assert parse_br_number("") == 0.0
    assert parse_br_number("0") == 0.0


def test_parse_date():
    """Testa parsing de datas."""
    from datetime import timezone
    dt = parse_date("01/01/2024")
    assert dt is not None
    assert dt.year == 2024
    assert dt.month == 1
    assert dt.day == 1
    assert dt.tzinfo == timezone.utc

    dt2 = parse_date("2024-01-01")
    assert dt2 is not None
    assert dt2.year == 2024

    assert parse_date("") is None
    assert parse_date("inválido") is None


def test_make_row_hash():
    """Testa geração de hash determinístico."""
    row1 = {"data": "01/01/2024", "campanha": "Camp A", "anuncio": "Ad 1", "gasto": "100"}
    row2 = {"data": "01/01/2024", "campanha": "Camp A", "anuncio": "Ad 1", "gasto": "100"}
    row3 = {"data": "01/01/2024", "campanha": "Camp B", "anuncio": "Ad 1", "gasto": "100"}

    h1 = make_row_hash(row1, "test.csv")
    h2 = make_row_hash(row2, "test.csv")
    h3 = make_row_hash(row3, "test.csv")

    assert h1 == h2  # Mesmo conteúdo = mesmo hash
    assert h1 != h3  # Conteúdo diferente = hash diferente
    assert len(h1) == 24


def test_parse_meta_ads_csv():
    """Testa importação do CSV de exemplo."""
    fixture_path = Path(__file__).parent / "fixtures" / "meta_ads_export.csv"
    metrics = parse_meta_ads_csv(fixture_path)

    assert len(metrics) == 20
    assert all(isinstance(m, AdMetric) for m in metrics)

    # Verifica primeiro registro
    m = metrics[0]
    assert m.campanha == "Campanha Inglês"
    assert m.conjunto == "Conjunto 1"
    assert m.anuncio == "Anúncio VSL 1"
    assert m.gasto == 150.50
    assert m.impressoes == 10000
    assert m.cliques == 500
    assert m.compras == 10
    assert m.receita == 2000.00
    assert m.plays_3s == 3000
    assert m.fonte == "meta_ads"
    assert m.arquivo_origem == "meta_ads_export.csv"
    assert m.row_hash == make_row_hash({
        "data": "01/01/2024",
        "campanha": "Campanha Inglês",
        "conjunto": "Conjunto 1",
        "anuncio": "Anúncio VSL 1",
        "gasto": "150.50",
    }, "meta_ads_export.csv")


def test_bulk_upsert_deduplication(test_repository: Repository):
    """Testa que bulk_upsert ignora duplicatas pelo row_hash."""
    fixture_path = Path(__file__).parent / "fixtures" / "meta_ads_export.csv"
    metrics = parse_meta_ads_csv(fixture_path)

    # Primeira importação
    imp1, dup1, err1 = test_repository.bulk_upsert_ad_metrics(metrics)
    assert imp1 == 20
    assert dup1 == 0
    assert err1 == 0

    # Segunda importação (mesmos dados)
    imp2, dup2, err2 = test_repository.bulk_upsert_ad_metrics(metrics)
    assert imp2 == 0
    assert dup2 == 20
    assert err2 == 0


# ===== TESTES ANALISTA =====

def test_diagnosticar_anuncio_dados_insuficientes():
    """Gasto < 2x CPA alvo → AGUARDAR."""
    ad = AdMetric(
        data=None,
        campanha="Teste",
        conjunto="Conjunto",
        anuncio="Anúncio Teste",
        gasto=50.0,  # < 2 * 50 = 100
        impressoes=1000,
        cliques=50,
        compras=1,
        receita=200.0,
        plays_3s=200,
        fonte="test",
        arquivo_origem="test.csv",
        row_hash="hash1",
    )
    diag = diagnosticar_anuncio(ad, cpa_alvo=50.0, roas_alvo=2.0)
    assert diag.acao == "AGUARDAR"
    assert diag.regra == "DADOS_INSUFICIENTES"


def test_diagnosticar_anuncio_problema_criativo_ctr_baixo():
    """CTR < 1% → TESTAR_CRIATIVO."""
    ad = AdMetric(
        data=None,
        campanha="Teste",
        conjunto="Conjunto",
        anuncio="Anúncio Teste",
        gasto=200.0,  # > 2 * 50
        impressoes=10000,
        cliques=50,  # CTR = 0.5% < 1%
        compras=2,
        receita=300.0,
        plays_3s=3000,
        fonte="test",
        arquivo_origem="test.csv",
        row_hash="hash2",
    )
    diag = diagnosticar_anuncio(ad, cpa_alvo=50.0, roas_alvo=2.0)
    assert diag.acao == "TESTAR_CRIATIVO"
    assert diag.regra == "PROBLEMA_CRIATIVO"
    assert "CTR" in diag.detalhes


def test_diagnosticar_anuncio_problema_criativo_hook_baixo():
    """Hook rate < 25% → TESTAR_CRIATIVO."""
    ad = AdMetric(
        data=None,
        campanha="Teste",
        conjunto="Conjunto",
        anuncio="Anúncio Teste",
        gasto=200.0,
        impressoes=10000,
        cliques=200,  # CTR = 2% OK
        compras=2,
        receita=300.0,
        plays_3s=2000,  # Hook rate = 20% < 25%
        fonte="test",
        arquivo_origem="test.csv",
        row_hash="hash3",
    )
    diag = diagnosticar_anuncio(ad, cpa_alvo=50.0, roas_alvo=2.0)
    assert diag.acao == "TESTAR_CRIATIVO"
    assert diag.regra == "PROBLEMA_CRIATIVO"
    assert "Hook" in diag.detalhes


def test_diagnosticar_anuncio_problema_pagina():
    """CTR OK, conversão < 1% → TESTAR_PAGINA."""
    ad = AdMetric(
        data=None,
        campanha="Teste",
        conjunto="Conjunto",
        anuncio="Anúncio Teste",
        gasto=200.0,
        impressoes=10000,
        cliques=300,  # CTR = 3% OK
        compras=2,  # Conversão = 0.67% < 1%
        receita=300.0,
        plays_3s=3000,
        fonte="test",
        arquivo_origem="test.csv",
        row_hash="hash4",
    )
    diag = diagnosticar_anuncio(ad, cpa_alvo=50.0, roas_alvo=2.0)
    assert diag.acao == "TESTAR_PAGINA"
    assert diag.regra == "PROBLEMA_PAGINA_OFERTA"
    assert "Conversão" in diag.detalhes


def test_diagnosticar_anuncio_escalar():
    """CPA ≤ alvo E ROAS ≥ alvo → ESCALAR."""
    ad = AdMetric(
        data=None,
        campanha="Teste",
        conjunto="Conjunto",
        anuncio="Anúncio Bom",
        gasto=500.0,
        impressoes=20000,
        cliques=1000,
        compras=20,  # CPA = 25 ≤ 50
        receita=2000.0,  # ROAS = 4.0 ≥ 2.0
        plays_3s=8000,
        fonte="test",
        arquivo_origem="test.csv",
        row_hash="hash5",
    )
    diag = diagnosticar_anuncio(ad, cpa_alvo=50.0, roas_alvo=2.0)
    assert diag.acao == "ESCALAR"
    assert diag.regra == "ESCALAR"


def test_diagnosticar_anuncio_pausar():
    """CPA > 1.5x alvo COM gasto ≥ 3x CPA alvo → PAUSAR."""
    ad = AdMetric(
        data=None,
        campanha="Teste",
        conjunto="Conjunto",
        anuncio="Anúncio Ruim",
        gasto=500.0,  # ≥ 3 * 50 = 150
        impressoes=20000,
        cliques=200,
        compras=2,  # CPA = 250 > 1.5 * 50 = 75
        receita=200.0,
        plays_3s=5000,
        fonte="test",
        arquivo_origem="test.csv",
        row_hash="hash6",
    )
    diag = diagnosticar_anuncio(ad, cpa_alvo=50.0, roas_alvo=2.0)
    assert diag.acao == "PAUSAR"
    assert diag.regra == "PAUSAR"


def test_gerar_resumo_analista():
    """Testa geração do resumo textual."""
    from datetime import datetime, timezone
    today = datetime.now(timezone.utc)
    ads = [
        AdMetric(data=today, campanha="C1", conjunto="A", anuncio="A1", gasto=500, impressoes=20000, cliques=1000, compras=20, receita=2000, plays_3s=8000, fonte="t", arquivo_origem="f", row_hash="h1"),
        AdMetric(data=today, campanha="C1", conjunto="A", anuncio="A2", gasto=500, impressoes=20000, cliques=200, compras=2, receita=200, plays_3s=5000, fonte="t", arquivo_origem="f", row_hash="h2"),
        AdMetric(data=today, campanha="C2", conjunto="B", anuncio="A3", gasto=100, impressoes=5000, cliques=50, compras=1, receita=100, plays_3s=1000, fonte="t", arquivo_origem="f", row_hash="h3"),
        # Anúncio com CTR baixo -> TESTAR_CRIATIVO
        AdMetric(data=today, campanha="C3", conjunto="C", anuncio="A4", gasto=200, impressoes=10000, cliques=50, compras=2, receita=300, plays_3s=2000, fonte="t", arquivo_origem="f", row_hash="h4"),
        # Anúncio com conversão baixa -> TESTAR_PAGINA
        AdMetric(data=today, campanha="C3", conjunto="C", anuncio="A5", gasto=200, impressoes=10000, cliques=300, compras=2, receita=300, plays_3s=3000, fonte="t", arquivo_origem="f", row_hash="h5"),
    ]
    resumo = gerar_resumo_analista(ads, cpa_alvo=50.0, roas_alvo=2.0)
    assert "ESCALAR" in resumo
    assert "PAUSAR" in resumo
    # O resumo usa "TESTAR CRIATIVO" e "TESTAR PÁGINA" (com espaço/acento)
    assert "TESTAR CRIATIVO" in resumo or "TESTAR PÁGINA" in resumo
    assert "TOP 3 GANCHOS" in resumo
    assert len(resumo) <= 1500  # limite de caracteres


# ===== TESTES CRM =====

def test_crm_lead_novo(test_repository: Repository):
    """Testa criação de lead via comando."""
    result = processar_comando_crm(test_repository, '/lead novo "João Silva" "11999999999" meta_ads "Curso Inglês" 197')
    assert "✅ Lead" in result
    assert "#" in result

    # Verifica no banco
    leads = test_repository.list_leads()
    assert len(leads) == 1
    assert leads[0].nome == "João Silva"
    assert leads[0].contato == "11999999999"
    assert leads[0].origem == "meta_ads"
    assert leads[0].produto == "Curso Inglês"
    assert leads[0].ticket == 197.0
    assert leads[0].etapa == "NOVO"


def test_crm_lead_mover(test_repository: Repository):
    """Testa mover lead de etapa."""
    # Cria lead
    processar_comando_crm(test_repository, '/lead novo "Maria" "11888888888" organico "Curso Espanhol" 297')
    leads = test_repository.list_leads()
    lead_id = leads[0].id

    # Move para QUALIFICADO
    result = processar_comando_crm(test_repository, f"/lead mover {lead_id} QUALIFICADO")
    assert "✅ Lead" in result
    assert "QUALIFICADO" in result

    lead = test_repository.get_lead(lead_id)
    assert lead.etapa == "QUALIFICADO"

    # Move para etapa inválida
    result = processar_comando_crm(test_repository, f"/lead mover {lead_id} INVALIDA")
    assert "inválida" in result.lower()


def test_crm_lead_apagar_lgpd(test_repository: Repository):
    """Testa exclusão de lead (LGPD)."""
    processar_comando_crm(test_repository, '/lead novo "Teste Apagar" "11777777777" indicacao "Produto X" 97')
    leads = test_repository.list_leads()
    lead_id = leads[0].id

    # Adiciona interação
    interacao = Interacao(lead_id=lead_id, tipo="WHATSAPP", texto="Olá")
    test_repository.add_interacao(interacao)

    # Apaga
    result = processar_comando_crm(test_repository, f"/lead apagar {lead_id}")
    assert "✅ Lead" in result
    assert "removidos (LGPD)" in result

    # Verifica que foi removido
    leads = test_repository.list_leads()
    assert len(leads) == 0
    # Interações também devem ter sido removidas
    interacoes = test_repository.get_interacoes_lead(lead_id)
    assert len(interacoes) == 0


def test_crm_funil_resumo(test_repository: Repository):
    """Testa resumo do funil."""
    # Cria leads em diferentes etapas
    processar_comando_crm(test_repository, '/lead novo "Lead 1" "" meta_ads "" 0')
    processar_comando_crm(test_repository, '/lead novo "Lead 2" "" organico "" 0')
    processar_comando_crm(test_repository, '/lead novo "Lead 3" "" meta_ads "" 0')

    leads = test_repository.list_leads()
    processar_comando_crm(test_repository, f"/lead mover {leads[1].id} QUALIFICADO")
    processar_comando_crm(test_repository, f"/lead mover {leads[2].id} GANHO")

    result = processar_comando_crm(test_repository, "/funil")
    assert "FUNIL DE VENDAS" in result
    assert "Total de leads: 3" in result
    assert "NOVO: 1" in result
    assert "QUALIFICADO: 1" in result
    assert "GANHO: 1" in result
    assert "NOVO → QUALIFICADO" in result


def test_importador_comando(test_repository: Repository):
    """Testa comando /importar (simulado via função direta)."""
    from escritorio.metricas.importador import parse_meta_ads_csv
    fixture_path = Path(__file__).parent / "fixtures" / "meta_ads_export.csv"
    metrics = parse_meta_ads_csv(fixture_path)

    imp, dup, err = test_repository.bulk_upsert_ad_metrics(metrics)
    assert imp == 20
    assert dup == 0
    assert err == 0

    # Re-importar mesmo arquivo
    imp2, dup2, err2 = test_repository.bulk_upsert_ad_metrics(metrics)
    assert imp2 == 0
    assert dup2 == 20

    # Verifica resumo (usa dias suficientes para cobrir dados de jan/2024: hoje ~2026, jan/2024 ~1000+ dias)
    summary = test_repository.get_ad_metrics_summary(days=1200)
    assert summary["gasto_total"] > 0
    assert summary["compras_total"] > 0
    assert summary["cpa_medio_7d"] >= 0
    assert summary["roas_7d"] >= 0
