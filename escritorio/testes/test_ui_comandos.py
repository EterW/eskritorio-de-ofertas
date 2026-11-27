"""Testes da camada de UI: roteamento de comandos do chat e ações rápidas.

Não abrem a janela (SDL dummy) e não tocam a rede.
"""

from __future__ import annotations

from typing import Any


from escritorio.ui.app import OfficeApp


class _FakeOrchestrator:
    """Orquestrador falso: registra as chamadas públicas da UI."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, tuple[Any, ...], dict[str, Any]]] = []

    def _record(self, name: str, *args: Any, **kwargs: Any) -> None:
        self.calls.append((name, args, kwargs))

    def submit_chat(self, text: str) -> None:
        self._record("submit_chat", text)

    def collect_offers(self, count: int = 8) -> None:
        self._record("collect_offers", count)

    def start_test(self, offer_id: str) -> None:
        self._record("start_test", offer_id)

    def register_test_spend(self, payload: str) -> None:
        self._record("register_test_spend", payload)

    def decide_test(self, payload: str) -> None:
        self._record("decide_test", payload)

    def deposit_cash(self, payload: str) -> None:
        self._record("deposit_cash", payload)

    def register_credit(self, payload: str) -> None:
        self._record("register_credit", payload)

    def generate_report(self) -> None:
        self._record("generate_report")

    def request_plan(self) -> None:
        self._record("request_plan")

    def queue_message(self, text: str, *, channel: str = "LOCAL") -> None:
        self._record("queue_message", text, channel=channel)

    def flush_messages(self) -> None:
        self._record("flush_messages")

    def toggle_agent(self, agent_id: str) -> None:
        self._record("toggle_agent", agent_id)

    def import_metrics(self, path: str) -> None:
        self._record("import_metrics", path)


def _app() -> tuple[OfficeApp, _FakeOrchestrator]:
    app = OfficeApp.__new__(OfficeApp)
    orchestrator = _FakeOrchestrator()
    app.orchestrator = orchestrator
    app.messages = []
    app.pending_chat = False
    app.snapshot = {
        "agents": [],
        "counters": {},
        "cash": {},
        "health": {},
        "state": "IA DESLIGADA",
        "mode": "DEMONSTRAÇÃO",
        "bot": "DESCONECTADO",
        "internet": "LOCAL",
        "monthly_goal": 2000.0,
        "pipeline": {},
        "messenger": {},
        "plan": None,
    }
    app.toast_message = ""
    app.toast_tone = "info"
    app.toast_until = 0.0
    return app, orchestrator


# ================================================================== COMANDOS


def test_comando_de_importar_e_interceptado():
    app, orchestrator = _app()
    app._submit_text("/importar arquivo.csv")

    assert orchestrator.calls == [("import_metrics", ("arquivo.csv",), {})]
    assert app.messages[0]["content"] == "/importar arquivo.csv"


def test_comando_de_coletar_vai_para_o_orquestrador():
    app, orchestrator = _app()
    app._submit_text("/coletar 12")
    assert orchestrator.calls == [("collect_offers", (12,), {})]


def test_coletar_sem_numero_usa_o_padrao():
    app, orchestrator = _app()
    app._submit_text("/coletar")
    assert orchestrator.calls == [("collect_offers", (8,), {})]


def test_coletar_com_numero_invalido_usa_o_padrao():
    app, orchestrator = _app()
    app._submit_text("/coletar abc")
    assert orchestrator.calls == [("collect_offers", (8,), {})]


def test_coletar_com_texto_extra_ignora_o_que_sobra():
    app, orchestrator = _app()
    app._submit_text("/coletar 12 ofertas agora")
    assert orchestrator.calls == [("collect_offers", (12,), {})]


def test_teste_sem_id_mostra_uso_e_nao_chama_o_orquestrador():
    app, orchestrator = _app()
    app._submit_text("/teste")
    assert orchestrator.calls == []
    assert "Uso:" in app.messages[-1]["content"]


def test_comando_de_teste_abre_o_protocolo():
    app, orchestrator = _app()
    app._submit_text("/teste oferta-123")
    assert orchestrator.calls == [("start_test", ("oferta-123",), {})]


def test_comando_de_gasto_monta_o_payload():
    app, orchestrator = _app()
    app._submit_text("/gasto teste-1 20 campanha")
    assert orchestrator.calls == [("register_test_spend", ("teste-1|20|campanha",), {})]


def test_comando_de_decisao_monta_o_payload():
    app, orchestrator = _app()
    app._submit_text("/decisao teste-1 2 CONTINUAR")
    assert orchestrator.calls == [("decide_test", ("teste-1|2|CONTINUAR",), {})]


def test_comando_de_deposito_monta_o_payload():
    app, orchestrator = _app()
    app._submit_text("/deposito 150 aporte inicial")
    assert orchestrator.calls == [("deposit_cash", ("150|aporte inicial",), {})]


def test_comando_de_receita_monta_o_payload():
    app, orchestrator = _app()
    app._submit_text("/receita 25 venda confirmada")
    assert orchestrator.calls == [("register_credit", ("25|venda confirmada",), {})]


def test_comando_de_receita_com_flag_receber():
    app, orchestrator = _app()
    app._submit_text("/receita 40 comissao receber")
    assert orchestrator.calls == [("register_credit", ("40|comissao|receber",), {})]


def test_comando_de_receita_com_motivo_composto():
    app, orchestrator = _app()
    app._submit_text("/receita 40 comissao do produto premium")
    assert orchestrator.calls == [
        ("register_credit", ("40|comissao do produto premium",), {})
    ]


def test_deposito_sem_valor_mostra_uso_e_nao_chama_o_orquestrador():
    app, orchestrator = _app()
    app._submit_text("/deposito")
    assert orchestrator.calls == []
    assert "Uso:" in app.messages[-1]["content"]


def test_comando_de_relatorio_e_plano():
    app, orchestrator = _app()
    app._submit_text("/relatorio")
    app._submit_text("/plano")
    assert orchestrator.calls == [("generate_report", (), {}), ("request_plan", (), {})]


def test_alertar_sem_canal_usa_local():
    app, orchestrator = _app()
    app._submit_text("/alertar olá mundo")
    assert orchestrator.calls == [("queue_message", ("olá mundo",), {"channel": "LOCAL"})]


def test_alertar_com_canal_explicito():
    app, orchestrator = _app()
    app._submit_text("/alertar TELEGRAM olá mundo")
    assert orchestrator.calls == [
        ("queue_message", ("olá mundo",), {"channel": "TELEGRAM"})
    ]


def test_enviar_processa_a_fila():
    app, orchestrator = _app()
    app._submit_text("/enviar")
    assert orchestrator.calls == [("flush_messages", (), {})]


def test_texto_comum_vai_para_o_chat_do_diretor():
    app, orchestrator = _app()
    app._submit_text("qual o status do teste?")
    assert orchestrator.calls == [("submit_chat", ("qual o status do teste?",), {})]
    assert app.pending_chat is True


def test_texto_vazio_nao_faz_nada():
    app, orchestrator = _app()
    app._submit_text("")
    assert orchestrator.calls == []
    assert app.messages == []


# ================================================================== AÇÕES


def test_acao_coletar_dispara_a_coleta():
    app, orchestrator = _app()
    app._run_action("coletar")
    assert orchestrator.calls == [("collect_offers", (8,), {})]
    assert app.toast_message


def test_acao_plano_e_relatorio():
    app, orchestrator = _app()
    app._run_action("plano")
    app._run_action("relatorio")
    assert orchestrator.calls == [("request_plan", (), {}), ("generate_report", (), {})]


def test_acao_fila_processa_a_fila():
    app, orchestrator = _app()
    app._run_action("fila")
    assert orchestrator.calls == [("flush_messages", (), {})]


def test_acao_desconhecida_nao_faz_nada():
    app, orchestrator = _app()
    app._run_action("comando-inexistente")
    assert orchestrator.calls == []


# ================================================================== EVENTOS


def test_evento_cash_update_atualiza_o_painel():
    app, _ = _app()
    app._handle_cash_update(
        {
            "pocket": 150.0,
            "receivable": 40.0,
            "available": 175.0,
            "month_profit": 25.0,
            "message": "Receita registrada.",
        }
    )
    assert app.snapshot["cash"]["available"] == 175.0
    assert app.snapshot["counters"]["month_profit"] == 25.0
    assert app.messages[-1]["content"] == "Receita registrada."


def test_evento_test_update_atualiza_o_teste_do_painel():
    app, _ = _app()
    app._handle_test_update(
        {
            "test_id": "teste-1",
            "offer_id": "oferta-1",
            "day": 3,
            "total_days": 7,
            "spent": 20.0,
            "pocket_cap": 150.0,
            "status": "EM_ANDAMENTO",
            "decision_day_2": "CONTINUAR",
            "message": "Teste atualizado.",
        }
    )
    teste = app.snapshot["pipeline"]["test"]
    assert teste["day"] == 3
    assert teste["decision_day_2"] == "CONTINUAR"
    assert app.snapshot["test"] == teste


def test_evento_pipeline_report_mostra_a_melhor_oferta():
    app, _ = _app()
    app._handle_pipeline_report(
        {
            "total": 8,
            "validated": 5,
            "rejected": 3,
            "best_offer_id": "oferta-abc",
            "best_score": 82,
        }
    )
    texto = app.messages[-1]["content"]
    assert "8 oferta(s)" in texto
    assert "5 validada(s)" in texto
    assert "oferta-abc" in texto
