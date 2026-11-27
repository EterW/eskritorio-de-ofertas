"""Testes das Fases 2-6: ofertas, caixa, criativos, compliance, mensageiro,
relatórios e planejamento. Tudo offline, sem rede e sem envio de mensagens.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from escritorio.dados.models import Offer
from escritorio.orquestrador.creative import (
    ComplianceChecker,
    CreativeBrief,
    CreativeBuilder,
    brief_from_offer,
)
from escritorio.orquestrador.messenger import (
    MessageError,
    MessageStore,
    MessengerService,
)
from escritorio.orquestrador.offers import (
    OfferCandidate,
    OfferCollector,
    OfferScorer,
    OfferValidator,
    simulate_candidates,
)
from escritorio.orquestrador.planner import PlannerService
from escritorio.orquestrador.reports import ReportService
from escritorio.orquestrador.treasury import TreasuryError, TreasuryService


# ================================================================== OFERTAS


def test_scorer_da_nota_alta_para_oferta_completa():
    candidate = OfferCandidate(
        name="Curso completo de Excel",
        niche="educacao",
        price=97.0,
        commission=24.25,
        commission_rate=0.25,
        affiliate_status="ATIVO",
        region="BR",
        source_url="http://localhost/oferta/1",
        ticket_band="mid_ticket",
        signals=["ctr_alto", "urgencia", "gravidade"],
    )
    score, reasons, warnings = OfferScorer().score(candidate)
    assert score >= 80
    assert reasons
    assert warnings == []


def test_scorer_penaliza_oferta_sem_comissao():
    candidate = OfferCandidate(
        name="Oferta fraca",
        niche="saude",
        price=20.0,
        commission=0.0,
        affiliate_status="DESCONHECIDO",
        source_url="",
    )
    score, _, warnings = OfferScorer().score(candidate)
    assert score < 50
    assert any("comissão" in w.lower() for w in warnings)


def test_validator_rejeita_nicho_generico():
    candidate = OfferCandidate(
        name="Produto qualquer",
        niche="geral",
        price=30.0,
        commission=6.0,
        source_url="http://localhost/x",
    )
    result = OfferValidator().validate(candidate)
    assert result.valid is False
    assert result.status == "REJEITADA"
    assert any("nicho" in reason.lower() for reason in result.reasons)


def test_collector_persiste_e_deduplica(repository):
    collector = OfferCollector(repository)
    candidates = simulate_candidates(6)

    first = collector.collect(candidates, source="SIMULACAO")
    assert first.total == 6
    assert first.validated >= 1
    assert first.best_offer_id
    assert first.best_score > 0

    # Segunda rodada com os mesmos candidatos não duplica registros.
    before = len(collector.list_offers(limit=100))
    collector.collect(candidates, source="SIMULACAO")
    after = len(collector.list_offers(limit=100))
    assert after == before


def test_collector_registra_entrada_invalida_sem_quebrar(repository):
    collector = OfferCollector(repository)
    report = collector.collect([{"name": "", "niche": "x"}], source="TESTE")
    assert report.total == 1
    assert report.rejected == 1
    assert report.details[0]["warnings"]


# =================================================================== CAIXA


def test_gasto_bloqueado_acima_do_teto(repository):
    treasury = TreasuryService(repository, pocket_cap=150.0)
    treasury.deposit(50.0, reason="aporte inicial")
    with pytest.raises(TreasuryError):
        treasury.spend(120.0, reason="acima do teto")
    state = treasury.state()
    assert state.pocket == 50.0


def test_gasto_dentro_do_teto_e_registrado(repository):
    treasury = TreasuryService(repository, pocket_cap=150.0)
    treasury.deposit(100.0, reason="aporte")
    state = treasury.spend(30.0, reason="primeiro dia")
    assert state.pocket == 70.0
    assert state.available == 70.0


def test_aporte_do_dono_nao_vira_lucro(repository):
    treasury = TreasuryService(repository, pocket_cap=150.0)
    treasury.deposit(100.0, reason="aporte")
    assert treasury.state().month_profit == 0.0
    treasury.credit(25.0, reason="comissão recebida")
    assert treasury.state().month_profit == 25.0


def test_receivable_move_para_o_bolso(repository):
    treasury = TreasuryService(repository, pocket_cap=150.0)
    treasury.credit(25.0, reason="comissão a receber", as_receivable=True)
    state = treasury.state()
    assert state.receivable == 25.0
    assert state.pocket == 0.0
    assert state.available == 0.0

    state = treasury.move_receivable_to_pocket(25.0, reason="comissão confirmada")
    assert state.receivable == 0.0
    assert state.pocket == 25.0
    assert state.available == 25.0


def test_teste_respeita_teto_e_limite_diario(repository):
    treasury = TreasuryService(repository, pocket_cap=150.0)
    treasury.deposit(150.0, reason="aporte do teste")

    offer = Offer(
        id="oferta-teste-1",
        name="Oferta de teste",
        niche="educacao",
        price=50.0,
        commission=10.0,
        status="VALIDADA",
        score=90,
    )
    repository.upsert_offer(offer)

    progress = treasury.start_test("oferta-teste-1")
    assert progress.day == 1
    assert progress.total_days == 7
    assert progress.daily_limit == pytest.approx(150.0 / 7, abs=0.01)

    # Gasto acima do limite diário é bloqueado.
    with pytest.raises(TreasuryError):
        treasury.register_spend(progress.test_id, 50.0, reason="gasto grande")

    progress = treasury.register_spend(progress.test_id, 20.0, reason="dia 1")
    assert progress.spent == 20.0
    assert progress.remaining == 130.0


def test_teste_unico_por_oferta(repository):
    treasury = TreasuryService(repository, pocket_cap=150.0)
    treasury.deposit(150.0, reason="aporte")
    offer = Offer(id="oferta-teste-2", name="Outra", niche="saude", price=30.0, commission=6.0, status="VALIDADA")
    repository.upsert_offer(offer)

    treasury.start_test("oferta-teste-2")
    with pytest.raises(TreasuryError):
        treasury.start_test("oferta-teste-2")


def test_decisao_registrada_nos_dias_2_4_7(repository):
    treasury = TreasuryService(repository, pocket_cap=150.0)
    treasury.deposit(150.0, reason="aporte")
    offer = Offer(id="oferta-teste-3", name="Terceira", niche="financas", price=80.0, commission=16.0, status="VALIDADA")
    repository.upsert_offer(offer)
    progress = treasury.start_test("oferta-teste-3")

    progress = treasury.decide(progress.test_id, 2, "CONTINUAR")
    assert progress.decision_day_2 == "CONTINUAR"

    progress = treasury.decide(progress.test_id, 4, "PROMOVER")
    assert progress.status == "PROMISSORA"

    progress = treasury.decide(progress.test_id, 7, "ENCERRAR")
    assert progress.decision_day_7 == "ENCERRAR"
    assert progress.finished

    with pytest.raises(TreasuryError):
        treasury.decide(progress.test_id, 7, "CONTINUAR")


def test_decisao_em_dia_invalido_e_bloqueada(repository):
    treasury = TreasuryService(repository, pocket_cap=150.0)
    treasury.deposit(150.0, reason="aporte")
    offer = Offer(id="oferta-teste-4", name="Quarta", niche="hobby", price=60.0, commission=12.0, status="VALIDADA")
    repository.upsert_offer(offer)
    progress = treasury.start_test("oferta-teste-4")
    with pytest.raises(TreasuryError):
        treasury.decide(progress.test_id, 3, "CONTINUAR")


# ============================================================== CRIATIVOS


def test_criativo_gera_cinco_partes_e_marca_como_original():
    builder = CreativeBuilder()
    brief = CreativeBrief(
        offer_name="Curso de Excel",
        niche="educacao",
        price=97.0,
        commission=24.25,
        benefits=["praticar todo dia", "ter material de apoio"],
        objections=["não tenho tempo"],
        proof_facts=["12 aulas", "planilha de exercícios"],
    )
    draft = builder.build(brief)
    text = draft.to_text()
    for parte in ("GANCHO", "PROBLEMA", "BENEFÍCIO", "PROVA", "CTA"):
        assert parte in text
    assert "original" in " ".join(draft.notes).lower()


def test_compliance_bloqueia_promessa_de_ganho():
    checker = ComplianceChecker()
    result = checker.check("Ganhe R$ 5.000 por mês com este método!")
    assert result.approved is False
    assert result.severity == "ALTA"
    assert any("promessa" in f.lower() for f in result.findings)


def test_compliance_bloqueia_texto_muito_proximo_de_referencia():
    checker = ComplianceChecker()
    referencia = "Aprenda excel do zero com aulas práticas e material de apoio"
    result = checker.check(referencia, references=[referencia])
    assert result.approved is False
    assert result.similarity >= 0.75


def test_compliance_aprovacao_para_texto_neutro():
    checker = ComplianceChecker()
    result = checker.check("Veja como o curso funciona e decida se combina com você.")
    assert result.approved is True
    assert result.severity == "INFO"


def test_brief_from_offer_usa_dos_campos_confirmados(repository):
    offer = Offer(id="of-1", name="Oferta", niche="beleza", price=90.0, commission=18.0, status="VALIDADA")
    repository.upsert_offer(offer)
    from sqlmodel import Session, select

    with Session(repository.engine) as session:
        stored = session.exec(select(Offer).where(Offer.id == "of-1")).one()
        brief = brief_from_offer(stored)
    assert brief.offer_name == "Oferta"
    assert brief.price == 90.0


# ============================================================= MENSAGEIRO


def test_mensagem_vazia_e_bloqueada(repository, tmp_path: Path):
    store = MessageStore(tmp_path / "fila.json")
    messenger = MessengerService(repository, store)
    with pytest.raises(MessageError):
        messenger.queue("   ")


def test_fila_bloqueia_duplicata(repository, tmp_path: Path):
    store = MessageStore(tmp_path / "fila.json")
    messenger = MessengerService(repository, store)
    messenger.queue("alerta de teste", channel="LOCAL")
    with pytest.raises(MessageError):
        messenger.queue("alerta de teste", channel="LOCAL")


def test_mensagem_sem_canal_configurado_fica_pendente(repository, tmp_path: Path):
    store = MessageStore(tmp_path / "fila.json")
    messenger = MessengerService(repository, store)
    messenger.queue("alerta", channel="TELEGRAM")
    status = messenger.status()
    assert status["connected"] is False
    assert len(store.pending()) == 1

    result = asyncio.run(messenger.flush())
    assert result["sent"] == 0
    assert result["skipped"] == 1


def test_fila_persiste_entre_instancias(repository, tmp_path: Path):
    path = tmp_path / "fila.json"
    store_a = MessageStore(path)
    MessengerService(repository, store_a).queue("persistente", channel="LOCAL")
    store_b = MessageStore(path)
    assert len(store_b.all()) == 1
    assert store_b.all()[0].content == "persistente"


def test_status_mascara_destino(repository, tmp_path: Path):
    store = MessageStore(tmp_path / "fila.json")
    messenger = MessengerService(
        repository,
        store,
        telegram_token="123456:ABCDEFGHIJKLMNOPQRSTUVWXYZ",
        telegram_chat_id="123456789",
    )
    status = messenger.status()
    telegram = next(c for c in status["channels"] if c["channel"] == "TELEGRAM")
    assert telegram["configured"] is True
    assert "123456" not in telegram["destination_masked"]
    assert "..." in telegram["destination_masked"]


# ============================================================== RELATÓRIOS


def test_relatorio_diario_gera_html_markdown_json(repository, temp_settings):
    treasury = TreasuryService(repository, pocket_cap=150.0)
    collector = OfferCollector(repository)
    collector.collect(simulate_candidates(4), source="SIMULACAO")
    service = ReportService(repository, treasury, collector, temp_settings.reports_dir)

    report = service.build_daily()
    paths = service.save(report, basename="teste-relatorio")

    assert paths["html"].exists()
    assert paths["markdown"].exists()
    assert paths["json"].exists()
    html = paths["html"].read_text(encoding="utf-8")
    assert "ESCRITÓRIO DE OFERTAS" in html
    assert "SIMULADO" in html


def test_relatorio_marca_oferta_simulada(repository, temp_settings):
    treasury = TreasuryService(repository, pocket_cap=150.0)
    collector = OfferCollector(repository)
    collector.collect(simulate_candidates(3), source="SIMULACAO")
    service = ReportService(repository, treasury, collector, temp_settings.reports_dir)
    markdown = service.build_daily().to_markdown()
    assert "[SIMULADO]" in markdown


# ============================================================= PLANEJADOR


def test_plano_diario_dependencias_e_briefing(repository):
    planner = PlannerService(repository)
    plan = planner.build_plan(
        offers_found_today=3,
        validated_offers=1,
        active_test=False,
        pocket_free=150.0,
        monthly_goal=2000.0,
        month_profit=100.0,
    )
    assert plan.task_count == 11
    assert "BRIEFING" in plan.briefing
    tendencias = next(t for t in plan.tasks if t.agent_id == "tendencias")
    minerador = next(t for t in plan.tasks if t.agent_id == "minerador")
    arquivista = next(t for t in plan.tasks if t.agent_id == "arquivista")
    assert tendencias.depends_on == []
    assert tendencias.id in minerador.depends_on
    assert minerador.id in arquivista.depends_on


def test_plano_persistido_e_recuperado(repository):
    planner = PlannerService(repository)
    plan = planner.build_plan()
    planner.persist(plan)
    current = planner.current_plan()
    assert current is not None
    assert current["task_count"] == plan.task_count


def test_plano_avisa_quando_bolso_esta_cheio(repository):
    planner = PlannerService(repository)
    plan = planner.build_plan(pocket_free=0.0)
    assert any("Bolso" in note for note in plan.notes)


# ================================================================== COMANDOS


def test_comandos_de_caixa_do_orquestrador_sao_agendados(repository, temp_settings):
    """Aporte e receita viram comandos na fila do orquestrador."""

    from escritorio.orquestrador.orchestrator import OfficeOrchestrator

    events = asyncio.Queue()
    orchestrator = OfficeOrchestrator(repository, temp_settings, events)

    orchestrator.deposit_cash("150|aporte inicial")
    orchestrator.register_credit("25|venda confirmada")
    orchestrator.register_credit("40|comissão a receber|receber")

    agendados = [cmd for cmd, _ in orchestrator._pending_commands]
    assert agendados == ["deposito", "receita", "receita"]

    payloads = [payload for _, payload in orchestrator._pending_commands]
    assert payloads[0] == "150|aporte inicial"
    assert payloads[1] == "25|venda confirmada"
    assert payloads[2] == "40|comissão a receber|receber"


def test_comandos_de_caixa_tratam_valor_invalido(repository, temp_settings):
    """Valor não numérico vira erro local, não exceção."""

    from escritorio.orquestrador.orchestrator import OfficeOrchestrator
    from escritorio.orquestrador.treasury import TreasuryService

    events: asyncio.Queue = asyncio.Queue()
    orchestrator = OfficeOrchestrator(repository, temp_settings, events)
    orchestrator._treasury = TreasuryService(repository, pocket_cap=150.0)

    orchestrator._handle_deposit("abc")
    orchestrator._handle_credit("xyz")

    tipos = [event.type for event in events._queue]
    assert tipos == ["chat_reply", "chat_reply"]
    acoes = [event.data.get("action") for event in events._queue]
    assert acoes == ["DEPOSITO_ERRO", "RECEITA_ERRO"]


def test_deposito_e_receita_atualizam_o_snapshot(repository, temp_settings):
    """Aporte entra no disponível; receita confirmada entra no lucro."""

    from escritorio.orquestrador.orchestrator import OfficeOrchestrator
    from escritorio.orquestrador.treasury import TreasuryService

    events: asyncio.Queue = asyncio.Queue()
    orchestrator = OfficeOrchestrator(repository, temp_settings, events)
    orchestrator._treasury = TreasuryService(repository, pocket_cap=150.0)

    orchestrator._handle_deposit("150|aporte")
    orchestrator._handle_credit("25|venda")

    updates = [event.data for event in events._queue if event.type == "cash_update"]
    assert len(updates) == 2
    aporte, receita = updates
    assert abs(float(aporte["available"]) - 150.0) < 0.01
    assert abs(float(aporte["month_profit"])) < 0.01, "aporte não vira lucro"
    assert abs(float(receita["available"]) - 175.0) < 0.01
    assert abs(float(receita["month_profit"]) - 25.0) < 0.01, "receita vira lucro"


def test_receita_marcada_como_receber_nao_entra_no_lucro(repository, temp_settings):
    """``as_receivable`` só entra em receivable, nunca em month_profit."""

    from escritorio.orquestrador.orchestrator import OfficeOrchestrator
    from escritorio.orquestrador.treasury import TreasuryService

    events: asyncio.Queue = asyncio.Queue()
    orchestrator = OfficeOrchestrator(repository, temp_settings, events)
    orchestrator._treasury = TreasuryService(repository, pocket_cap=150.0)

    orchestrator._handle_credit("40|comissão|receber")

    update = next(event.data for event in events._queue if event.type == "cash_update")
    assert abs(float(update["receivable"]) - 40.0) < 0.01
    assert abs(float(update["month_profit"])) < 0.01
    assert abs(float(update["available"])) < 0.01


def test_fluxo_de_caixa_habilita_o_gasto_do_teste(repository, temp_settings):
    """Sem aporte não há gasto; com aporte o teto passa a valer."""

    from escritorio.orquestrador.treasury import TreasuryService

    treasury = TreasuryService(repository, pocket_cap=150.0)
    offer = Offer(
        id="oferta-caixa-1",
        name="Oferta do fluxo de caixa",
        niche="educacao",
        price=50.0,
        commission=10.0,
        status="VALIDADA",
        score=90,
    )
    repository.upsert_offer(offer)

    progress = treasury.start_test("oferta-caixa-1")
    with pytest.raises(TreasuryError):
        treasury.register_spend(progress.test_id, 10.0, reason="sem dinheiro")

    treasury.deposit(150.0, reason="aporte")
    depois = treasury.register_spend(progress.test_id, 10.0, reason="com dinheiro")
    assert abs(float(depois.spent) - 10.0) < 0.01
