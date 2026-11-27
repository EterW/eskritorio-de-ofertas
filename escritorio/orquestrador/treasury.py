"""Caixa, meta e protocolo de teste com limite rígido de bolso.

Regras implementadas aqui:

* O saldo do bolso nunca é debitado acima de ``pocket_cap``.
* O mesmo ``offer_id`` não pode ter dois testes ativos ao mesmo tempo.
* Um teste é considerado comprometente apenas com ``decision_day_7`` registrado.
* Toda movimentação gera uma linha no log local do agente Tesoureiro.
* Nenhum pagamento externo é executado: este módulo é bookkeeping local.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

from sqlmodel import Session, select

from ..dados.models import FinancialSnapshot, Offer, TestRun
from ..dados.repository import Repository

TEST_STATUS_PLANNED = "PLANEJADO"
TEST_STATUS_RUNNING = "EM_ANDAMENTO"
TEST_STATUS_PROMISING = "PROMISSORA"
TEST_STATUS_STOPPED = "ENCERRADA"
TEST_STATUS_REJECTED = "REJEITADA"

ACTIVE_STATUSES = (TEST_STATUS_PLANNED, TEST_STATUS_RUNNING, TEST_STATUS_PROMISING)


class TreasuryError(RuntimeError):
    """Regra de caixa violada."""


@dataclass(slots=True)
class CashState:
    """Estado consolidado do caixa."""

    pocket: float
    receivable: float
    available: float
    month_profit: float
    pocket_cap: float
    month: str

    @property
    def pocket_free(self) -> float:
        """Cota ainda não comprometida (aportes ainda não são gasto)."""

        return max(0.0, round(self.pocket_cap - self.pocket, 2))

    @property
    def available_free(self) -> float:
        """Dinheiro não comprometido por testes e ainda disponível."""

        return max(0.0, round(self.available, 2))

    @property
    def spendable(self) -> float:
        """Dinheiro realmente disponível para gastar agora."""

        return max(0.0, round(self.available, 2))

    def to_dict(self) -> dict[str, Any]:
        return {
            "pocket": self.pocket,
            "receivable": self.receivable,
            "available": self.available,
            "spendable": self.spendable,
            "month_profit": self.month_profit,
            "pocket_cap": self.pocket_cap,
            "pocket_free": self.pocket_free,
            "month": self.month,
        }


@dataclass(slots=True)
class TestProgress:
    """Progresso do teste de 7 dias de uma oferta."""

    test_id: str
    offer_id: str
    day: int
    total_days: int
    spent: float
    pocket_cap: float
    status: str
    decision_day_2: str | None
    decision_day_4: str | None
    decision_day_7: str | None
    daily_limit: float
    events: list[dict[str, Any]] = field(default_factory=list)

    @property
    def remaining(self) -> float:
        return max(0.0, round(self.pocket_cap - self.spent, 2))

    @property
    def finished(self) -> bool:
        return self.status in {TEST_STATUS_STOPPED, TEST_STATUS_REJECTED}

    def to_dict(self) -> dict[str, Any]:
        return {
            "test_id": self.test_id,
            "offer_id": self.offer_id,
            "day": self.day,
            "total_days": self.total_days,
            "spent": self.spent,
            "remaining": self.remaining,
            "pocket_cap": self.pocket_cap,
            "status": self.status,
            "decision_day_2": self.decision_day_2,
            "decision_day_4": self.decision_day_4,
            "decision_day_7": self.decision_day_7,
            "daily_limit": self.daily_limit,
            "events": self.events,
        }


class TreasuryService:
    """Operações de caixa, meta e protocolo de teste."""

    def __init__(self, repository: Repository, pocket_cap: float = 150.0) -> None:
        self.repository = repository
        self.pocket_cap = max(0.0, float(pocket_cap))

    # ------------------------------------------------------------------ caixa

    def state(self) -> CashState:
        snapshot = self.repository.financial_snapshot()
        month = date.today().strftime("%Y-%m")
        pocket = round(snapshot.pocket, 2)
        available = round(snapshot.available, 2)
        if available < 0:
            available = 0.0
        return CashState(
            pocket=pocket,
            receivable=round(snapshot.receivable, 2),
            available=available,
            month_profit=round(snapshot.month_profit, 2),
            pocket_cap=self.pocket_cap,
            month=month,
        )

    def _persist(self, state: CashState) -> None:
        self.repository.save_financial_snapshot(
            FinancialSnapshot(
                pocket=state.pocket,
                receivable=state.receivable,
                available=state.available,
                month_profit=state.month_profit,
            )
        )

    def spend(
        self,
        amount: float,
        *,
        reason: str = "",
        category: str = "TESTE",
        allow_over_cap: bool = False,
    ) -> CashState:
        """Debita do bolso respeitando o limite, salvo override explícito."""

        value = round(float(amount), 2)
        if value <= 0:
            raise TreasuryError("O valor do gasto deve ser maior que zero.")
        state = self.state()
        if not allow_over_cap and state.pocket + value > self.pocket_cap + 1e-9:
            raise TreasuryError(
                f"Gasto de R$ {value:.2f} excede o limite do bolso "
                f"(R$ {state.pocket:.2f} + R$ {value:.2f} > R$ {self.pocket_cap:.2f})."
            )
        if state.available < value - 1e-9:
            raise TreasuryError(
                f"Sem dinheiro disponível: restam R$ {state.available:.2f} "
                f"para gastar (gasto de R$ {value:.2f})."
            )
        # Debita do disponível; o "pocket" volta a ser o dinheiro em caixa.
        # allow_over_cap só ignora o TETO da cota, nunca a falta de dinheiro.
        state.available = round(state.available - value, 2)
        state.pocket = round(max(0.0, state.pocket - value), 2)
        self._persist(state)
        self.repository.add_agent_log(
            "tesoureiro",
            f"Gasto de R$ {value:.2f} em {category}: {reason or 'sem motivo informado'}",
            level="WARNING" if value > 0 else "INFO",
        )
        return state

    def credit(
        self,
        amount: float,
        *,
        reason: str = "",
        as_receivable: bool = False,
    ) -> CashState:
        """Credita valor. ``as_receivable=True`` separa o que ainda vai entrar.

        Aportes do próprio dono (colocada de dinheiro inicial) não contam como
        lucro do mês: só receita confirmada entra em ``month_profit``.
        """

        value = round(float(amount), 2)
        if value <= 0:
            raise TreasuryError("O valor do crédito deve ser maior que zero.")
        state = self.state()
        if as_receivable:
            # Ainda vai entrar: entra no receivable, não no lucro do mês.
            state.receivable = round(state.receivable + value, 2)
        else:
            # Receita confirmada aumenta o disponível e o lucro do mês.
            state.pocket = round(state.pocket + value, 2)
            state.available = round(state.available + value, 2)
            state.month_profit = round(state.month_profit + value, 2)
        self._persist(state)
        self.repository.add_agent_log(
            "tesoureiro",
            f"Crédito de R$ {value:.2f}: {reason or 'sem motivo informado'}",
        )
        return state

    def deposit(
        self,
        amount: float,
        *,
        reason: str = "",
    ) -> CashState:
        """Coloca dinheiro do próprio dono no bolso sem gerar lucro."""

        value = round(float(amount), 2)
        if value <= 0:
            raise TreasuryError("O valor do depósito deve ser maior que zero.")
        state = self.state()
        # Aporte do dono: aumenta o disponível e a cota, sem virar lucro.
        state.pocket = round(state.pocket + value, 2)
        state.available = round(state.available + value, 2)
        self._persist(state)
        self.repository.add_agent_log(
            "tesoureiro",
            f"Aporte do dono de R$ {value:.2f}: {reason or 'sem motivo informado'}",
        )
        return state

    def move_receivable_to_pocket(self, amount: float, *, reason: str = "") -> CashState:
        """Move parte do receivable para o bolso disponível (comissão recebida)."""

        value = round(float(amount), 2)
        if value <= 0:
            raise TreasuryError("O valor da movimentação deve ser maior que zero.")
        state = self.state()
        if value > state.receivable + 1e-9:
            raise TreasuryError(
                f"Valor a receber de R$ {value:.2f} maior que o receivable "
                f"de R$ {state.receivable:.2f}."
            )
        state.receivable = round(state.receivable - value, 2)
        state.pocket = round(state.pocket + value, 2)
        state.available = round(state.available + value, 2)
        # Só agora a receita é confirmada e entra no lucro do mês.
        state.month_profit = round(state.month_profit + value, 2)
        self._persist(state)
        self.repository.add_agent_log(
            "tesoureiro",
            f"R$ {value:.2f} movidos de 'a receber' para o bolso: {reason or 'sem motivo informado'}",
        )
        return state

    def goal_progress(self, goal: float) -> dict[str, Any]:
        state = self.state()
        target = max(0.0, float(goal))
        percent = 0.0 if target <= 0 else min(100.0, max(0.0, state.month_profit / target * 100.0))
        return {
            "goal": target,
            "profit": state.month_profit,
            "percent": round(percent, 1),
            "remaining": round(max(0.0, target - state.month_profit), 2),
            "month": state.month,
        }

    # ----------------------------------------------------------------- testes

    def _offer(self, offer_id: str) -> Offer | None:
        with Session(self.repository.engine) as session:
            offer = session.get(Offer, offer_id)
            if offer:
                session.expunge(offer)
            return offer

    def active_test(self) -> TestRun | None:
        return self.repository.active_test()

    def _committed_test_spend(self) -> float:
        """Soma já comprometida em testes ativos (evita estouro do teto)."""

        with Session(self.repository.engine) as session:
            rows = session.exec(
                select(TestRun).where(TestRun.status.in_(list(ACTIVE_STATUSES)))
            ).all()
            return round(sum(float(row.spent or 0.0) for row in rows), 2)

    def start_test(
        self,
        offer_id: str,
        *,
        pocket_cap: float | None = None,
        total_days: int = 7,
        daily_limit: float = 25.0,
    ) -> TestProgress:
        """Abre um teste de 7 dias para uma oferta validada."""

        offer = self._offer(offer_id)
        if offer is None:
            raise TreasuryError(f"Oferta {offer_id} não existe no banco local.")
        if offer.status not in {"VALIDADA", "ENCONTRADA"}:
            raise TreasuryError(
                f"Oferta {offer_id} está com status {offer.status}; "
                "só ofertas ENCONTRADA ou VALIDADA podem entrar em teste."
            )

        with Session(self.repository.engine) as session:
            existing = session.exec(
                select(TestRun)
                .where(TestRun.offer_id == offer_id)
                .where(TestRun.status.in_(list(ACTIVE_STATUSES)))
                .limit(1)
            ).first()
            if existing:
                raise TreasuryError(
                    f"A oferta {offer_id} já tem o teste {existing.id} em andamento."
                )

        cap = self.pocket_cap if pocket_cap is None else max(0.0, float(pocket_cap))
        state = self.state()
        # "Espaço livre" = cota do bolso ainda não comprometida menos o que
        # já foi gasto em testes ativos.
        committed = self._committed_test_spend()
        free = round(min(cap, state.pocket_cap) - committed, 2)
        if free <= 0:
            raise TreasuryError(
                f"Sem espaço no bolso: R$ {committed:.2f} já comprometidos em testes "
                f"ativos (cota de R$ {cap:.2f}). Faça um aporte antes de abrir outro teste."
            )
        # O teto do teste é o espaço livre real, nunca o limite total.
        cap = free

        test_id = f"teste-{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        test = TestRun(
            id=test_id,
            offer_id=offer_id,
            status=TEST_STATUS_PLANNED,
            spent=0.0,
            pocket_cap=cap,
            day=1,
            total_days=max(1, int(total_days)),
            started_at=now,
            ends_at=now + timedelta(days=max(1, int(total_days))),
        )
        with Session(self.repository.engine) as session:
            session.add(test)
            session.commit()

        self.repository.add_agent_log(
            "professor",
            f"Teste {test_id} aberto para a oferta {offer_id} (limite R$ {cap:.2f}).",
        )
        return self.progress(test_id)

    def progress(self, test_id: str) -> TestProgress:
        with Session(self.repository.engine) as session:
            test = session.get(TestRun, test_id)
            if test is None:
                raise TreasuryError(f"Teste {test_id} não encontrado.")
            data = {
                "test_id": test.id,
                "offer_id": test.offer_id,
                "day": test.day,
                "total_days": test.total_days,
                "spent": round(test.spent, 2),
                "pocket_cap": test.pocket_cap,
                "status": test.status,
                "decision_day_2": test.decision_day_2,
                "decision_day_4": test.decision_day_4,
                "decision_day_7": test.decision_day_7,
                "daily_limit": round(test.pocket_cap / max(1, test.total_days), 2),
                "events": [],
            }
            session.expunge(test)
        return TestProgress(**data)

    def register_spend(
        self,
        test_id: str,
        amount: float,
        *,
        reason: str = "",
        day: int | None = None,
    ) -> TestProgress:
        """Registra gasto do teste e debita o bolso respeitando o teto."""

        value = round(float(amount), 2)
        if value <= 0:
            raise TreasuryError("O valor do gasto deve ser maior que zero.")

        state_available = self.state().available
        with Session(self.repository.engine) as session:
            test = session.get(TestRun, test_id)
            if test is None:
                raise TreasuryError(f"Teste {test_id} não encontrado.")
            if test.status not in ACTIVE_STATUSES:
                raise TreasuryError(
                    f"Teste {test_id} está encerrado ({test.status}); não aceita mais gastos."
                )
            current_day = int(day or test.day)
            if current_day < 1 or current_day > test.total_days:
                raise TreasuryError(
                    f"Dia {current_day} fora do intervalo 1-{test.total_days}."
                )
            daily_limit = round(test.pocket_cap / max(1, test.total_days), 2)
            spent_today = round(test.spent, 2)
            if spent_today + value > test.pocket_cap + 1e-9:
                raise TreasuryError(
                    f"Gasto de R$ {value:.2f} excede o teto do teste "
                    f"(R$ {spent_today:.2f} + R$ {value:.2f} > R$ {test.pocket_cap:.2f})."
                )
            if value > daily_limit + 1e-9:
                raise TreasuryError(
                    f"Gasto diário de R$ {value:.2f} excede o limite de "
                    f"R$ {daily_limit:.2f} (R$ {test.pocket_cap:.2f} / {test.total_days} dias)."
                )
            if state_available < value:
                raise TreasuryError(
                    f"Sem dinheiro disponível: restam R$ {state_available:.2f} "
                    f"para gastar (gasto de R$ {value:.2f})."
                )
            test.spent = round(test.spent + value, 2)
            test.day = current_day
            if test.status == TEST_STATUS_PLANNED:
                test.status = TEST_STATUS_RUNNING
            session.add(test)
            session.commit()
            # Recarrega antes de sair da sessão: o código abaixo usa `test` já desanexado.
            session.refresh(test)

        self.spend(
            value,
            reason=f"teste {test_id} dia {current_day}: {reason or 'gasto de mídia'}",
            category="TESTE",
            allow_over_cap=True,
        )
        self.repository.add_agent_log(
            "professor",
            f"Gasto de R$ {value:.2f} no teste {test_id} (dia {current_day}/{test.total_days}).",
        )
        return self.progress(test_id)

    def decide(
        self,
        test_id: str,
        day: int,
        decision: str,
        *,
        note: str = "",
    ) -> TestProgress:
        """Registra a decisão dos dias 2, 4 e 7."""

        if day not in (2, 4, 7):
            raise TreasuryError("Decisões só existem nos dias 2, 4 e 7.")
        normalized = decision.strip().upper()
        allowed = {"CONTINUAR", "PAUSAR", "INTERROMPER", "PROMOVER", "ENCERRAR"}
        if normalized not in allowed:
            raise TreasuryError(
                f"Decisão inválida: {decision}. Use uma de {sorted(allowed)}."
            )

        with Session(self.repository.engine) as session:
            test = session.get(TestRun, test_id)
            if test is None:
                raise TreasuryError(f"Teste {test_id} não encontrado.")
            if test.status in {TEST_STATUS_STOPPED, TEST_STATUS_REJECTED}:
                raise TreasuryError(f"Teste {test_id} já está encerrado.")
            field_name = f"decision_day_{day}"
            setattr(test, field_name, normalized)
            if normalized in {"INTERROMPER", "ENCERRAR"}:
                test.status = TEST_STATUS_REJECTED
            elif normalized == "PROMOVER":
                test.status = TEST_STATUS_PROMISING
            elif normalized == "PAUSAR":
                test.status = TEST_STATUS_PLANNED
            else:
                test.status = TEST_STATUS_RUNNING
            session.add(test)
            session.commit()
            # Recarrega antes de sair da sessão: o código abaixo usa `test` já desanexado.
            session.refresh(test)

        self.repository.add_agent_log(
            "professor",
            f"Decisão dia {day} do teste {test_id}: {normalized}. {note}".strip(),
        )
        return self.progress(test_id)

    def close_test(self, test_id: str, *, final_status: str = TEST_STATUS_STOPPED) -> TestProgress:
        """Encerra o teste e consolida o saldo de gasto no relatório."""

        normalized = final_status.strip().upper()
        if normalized not in {TEST_STATUS_STOPPED, TEST_STATUS_REJECTED}:
            raise TreasuryError("Final status deve ser ENCERRADA ou REJEITADA.")
        with Session(self.repository.engine) as session:
            test = session.get(TestRun, test_id)
            if test is None:
                raise TreasuryError(f"Teste {test_id} não encontrado.")
            if test.status in {TEST_STATUS_STOPPED, TEST_STATUS_REJECTED}:
                raise TreasuryError(f"Teste {test_id} já está encerrado.")
            test.status = normalized
            test.decision_day_7 = test.decision_day_7 or normalized
            session.add(test)
            session.commit()
        self.repository.add_agent_log(
            "professor",
            f"Teste {test_id} encerrado com status {normalized}.",
        )
        return self.progress(test_id)

    def list_tests(self, limit: int = 20) -> list[TestProgress]:
        with Session(self.repository.engine) as session:
            rows = list(
                session.exec(select(TestRun).order_by(TestRun.started_at.desc()).limit(limit))
            )
            result: list[TestProgress] = []
            for row in rows:
                data = {
                    "test_id": row.id,
                    "offer_id": row.offer_id,
                    "day": row.day,
                    "total_days": row.total_days,
                    "spent": round(row.spent, 2),
                    "pocket_cap": row.pocket_cap,
                    "status": row.status,
                    "decision_day_2": row.decision_day_2,
                    "decision_day_4": row.decision_day_4,
                    "decision_day_7": row.decision_day_7,
                    "daily_limit": round(row.pocket_cap / max(1, row.total_days), 2),
                    "events": [],
                }
                result.append(TestProgress(**data))
                session.expunge(row)
        return result
