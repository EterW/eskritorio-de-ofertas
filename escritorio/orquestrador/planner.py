"""Planejador do escritório: agenda diária, briefing e fila de trabalho.

O Planejador é determinístico e roda localmente. Ele:

1. Monta a agenda do dia a partir dos agentes ativos.
2. Gera um briefing em texto para o Diretor e para o Arquivista.
3. Distribui tarefas entre os agentes respeitando a dependência entre eles
   (Minerador -> Verificador -> Professor -> Tesoureiro).
4. Grava tudo no SQLite para histórico.

Nenhum agente exterior é acionado: o plano é a fonte de verdade do que a
simulação executa e o que os conectores reais vão consumir.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from ..dados.repository import Repository
from .agents import AGENT_DEFINITIONS

logger = logging.getLogger(__name__)

# Ordem canônica do fluxo de trabalho.
PIPELINE_AGENTS: tuple[str, ...] = (
    "minerador",
    "tendencias",
    "funil",
    "numeros",
    "verificador",
    "clonador",
    "professor",
    "tesoureiro",
    "compliance",
    "mensageiro",
    "arquivista",
)

AGENT_BY_ID: dict[str, dict[str, str]] = {item["id"]: item for item in AGENT_DEFINITIONS}


@dataclass(slots=True)
class PlannedTask:
    """Uma tarefa planejada para um agente."""

    id: str
    agent_id: str
    title: str
    detail: str
    priority: int
    depends_on: list[str] = field(default_factory=list)
    status: str = "PENDENTE"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "agent_id": self.agent_id,
            "title": self.title,
            "detail": self.detail,
            "priority": self.priority,
            "depends_on": list(self.depends_on),
            "status": self.status,
        }


@dataclass(slots=True)
class DailyPlan:
    """Plano completo de um dia."""

    day: date
    generated_at: datetime
    tasks: list[PlannedTask] = field(default_factory=list)
    briefing: str = ""
    notes: list[str] = field(default_factory=list)

    @property
    def task_count(self) -> int:
        return len(self.tasks)

    def to_dict(self) -> dict[str, Any]:
        return {
            "day": self.day.isoformat(),
            "generated_at": self.generated_at.isoformat(),
            "task_count": self.task_count,
            "tasks": [task.to_dict() for task in self.tasks],
            "briefing": self.briefing,
            "notes": list(self.notes),
        }


class PlannerService:
    """Gera o plano diário e o briefing correspondente."""

    def __init__(self, repository: Repository) -> None:
        self.repository = repository

    @staticmethod
    def _task_id(day: date, agent_id: str, title: str) -> str:
        seed = f"{day.isoformat()}|{agent_id}|{title}"
        return f"plan-{hashlib.sha256(seed.encode('utf-8')).hexdigest()[:12]}"

    def _make_task(
        self,
        *,
        day: date,
        agent_id: str,
        title: str,
        detail: str,
        priority: int,
        depends_on: list[str] | None = None,
    ) -> PlannedTask:
        """Cria a tarefa com dependências já resolvidas para este plano.

        As dependências são resolvidas por (agente, título) dentro do mesmo
        plano, o que mantém os IDs estáveis e a cadeia coerente.
        """

        return PlannedTask(
            id=self._task_id(day, agent_id, title),
            agent_id=agent_id,
            title=title,
            detail=detail,
            priority=priority,
            depends_on=list(depends_on or []),
        )

    def build_plan(
        self,
        *,
        day: date | None = None,
        offers_found_today: int = 0,
        validated_offers: int = 0,
        active_test: bool = False,
        pocket_free: float = 0.0,
        monthly_goal: float = 2000.0,
        month_profit: float = 0.0,
    ) -> DailyPlan:
        target_day = day or date.today()
        plan = DailyPlan(day=target_day, generated_at=datetime.now(timezone.utc))

        tendencias_task = self._make_task(
            day=target_day,
            agent_id="tendencias",
            title="Mapear nichos",
            detail="Priorizar nichos e regiões com maior chance de conversão no período.",
            priority=1,
        )
        tendencias_id = tendencias_task.id
        plan.tasks.append(tendencias_task)

        minerador_task = self._make_task(
            day=target_day,
            agent_id="minerador",
            title="Coletar ofertas",
            detail=(
                "Buscar ofertas candidatas nos conectores configurados e "
                "registrar cada uma com origem, preço e comissão confirmados."
            ),
            priority=2,
            depends_on=[tendencias_id],
        )
        minerador_id = minerador_task.id
        plan.tasks.append(minerador_task)

        funil_task = self._make_task(
            day=target_day,
            agent_id="funil",
            title="Analisar página",
            detail="Conferir preço, bônus e clareza da oferta antes da validação.",
            priority=3,
            depends_on=[minerador_id],
        )
        funil_id = funil_task.id
        plan.tasks.append(funil_task)

        numeros_task = self._make_task(
            day=target_day,
            agent_id="numeros",
            title="Calcular margem",
            detail="Separar custo, comissão estimada e lucro potencial sem inventar métricas.",
            priority=4,
            depends_on=[funil_id],
        )
        numeros_id = numeros_task.id
        plan.tasks.append(numeros_task)

        verificador_task = self._make_task(
            day=target_day,
            agent_id="verificador",
            title="Validar oferta",
            detail="Checar sinais de golpe, coerência de preço e status do programa de afiliado.",
            priority=5,
            depends_on=[funil_id, numeros_id],
        )
        verificador_id = verificador_task.id
        plan.tasks.append(verificador_task)

        clonador_task = self._make_task(
            day=target_day,
            agent_id="clonador",
            title="Criar criativos originais",
            detail="Produzir variações de gancho, problema, benefício, prova e CTA sem copiar terceiros.",
            priority=6,
            depends_on=[verificador_id],
        )
        clonador_id = clonador_task.id
        plan.tasks.append(clonador_task)

        compliance_task = self._make_task(
            day=target_day,
            agent_id="compliance",
            title="Revisar criativos",
            detail="Bloquear promessa de ganho, escassez falsa e qualquer menção a terceiro sem prova.",
            priority=7,
            depends_on=[clonador_id],
        )
        compliance_id = compliance_task.id
        plan.tasks.append(compliance_task)

        professor_task = self._make_task(
            day=target_day,
            agent_id="professor",
            title="Testar anúncio",
            detail=(
                f"Conduzir o protocolo de 7 dias respeitando o limite diário "
                f"(R$ {max(0.0, pocket_free):,.2f} livres no bolso)."
                if not active_test
                else "Acompanhar o teste em andamento e registrar a decisão do dia."
            ),
            priority=8,
            depends_on=[compliance_id],
        )
        professor_id = professor_task.id
        plan.tasks.append(professor_task)

        tesoureiro_task = self._make_task(
            day=target_day,
            agent_id="tesoureiro",
            title="Conferir caixa",
            detail="Atualizar bolso, a receber e disponível; confirmar que nada passou do teto.",
            priority=9,
            depends_on=[professor_id],
        )
        tesoureiro_id = tesoureiro_task.id
        plan.tasks.append(tesoureiro_task)

        mensageiro_task = self._make_task(
            day=target_day,
            agent_id="mensageiro",
            title="Enviar alertas aprovados",
            detail="Despachar apenas as mensagens que o dono aprovou; nada sai sem essa aprovação.",
            priority=10,
            depends_on=[tesoureiro_id],
        )
        plan.tasks.append(mensageiro_task)

        arquivista_task = self._make_task(
            day=target_day,
            agent_id="arquivista",
            title="Arquivar o dia",
            detail="Gravar o relatório diário, o estado do caixa e as decisões do teste.",
            priority=11,
            depends_on=[tesoureiro_id, minerador_id, compliance_id],
        )
        arquivista_id = arquivista_task.id
        plan.tasks.append(arquivista_task)
        logger.debug(
            "Plano %s: minerador=%s arquivista=%s", target_day, minerador_id, arquivista_id
        )

        goal_percent = 0.0 if monthly_goal <= 0 else min(100.0, max(0.0, month_profit / monthly_goal * 100.0))
        plan.briefing = self._build_briefing(
            plan=plan,
            offers_found_today=offers_found_today,
            validated_offers=validated_offers,
            active_test=active_test,
            pocket_free=pocket_free,
            goal_percent=goal_percent,
            month_profit=month_profit,
            monthly_goal=monthly_goal,
        )
        if not active_test:
            plan.notes.append(
                "Nenhum teste em andamento: o Professor inicia um quando houver oferta validada."
            )
        if pocket_free <= 0:
            plan.notes.append(
                "Bolso sem espaço livre: o Professor não pode iniciar gasto até a liberação."
            )
        return plan

    def _build_briefing(
        self,
        *,
        plan: DailyPlan,
        offers_found_today: int,
        validated_offers: int,
        active_test: bool,
        pocket_free: float,
        goal_percent: float,
        month_profit: float,
        monthly_goal: float,
    ) -> str:
        lines = [
            f"BRIEFING DE {plan.day.strftime('%d/%m/%Y')}",
            "",
            f"Ofertas encontradas hoje: {offers_found_today}",
            f"Ofertas validadas no total: {validated_offers}",
            f"Teste em andamento: {'sim' if active_test else 'não'}",
            f"Espaço livre no bolso: R$ {pocket_free:,.2f}",
            f"Meta mensal: {goal_percent:.1f}% (R$ {month_profit:,.2f} de R$ {monthly_goal:,.2f})",
            "",
            "Sequência de trabalho:",
        ]
        for task in plan.tasks:
            agent = AGENT_BY_ID.get(task.agent_id, {})
            lines.append(f"  {task.priority:02d}. {agent.get('name', task.agent_id)} — {task.title}")
        lines.append("")
        lines.append("Regras que não se negociam: sem promessa de ganho, sem cópia de criativo de")
        lines.append("terceiro, sem gasto acima do teto do bolso e sem envio de mensagem não aprovada.")
        return "\n".join(lines)

    def persist(self, plan: DailyPlan) -> None:
        """Grava as tarefas do plano no SQLite para histórico."""

        for task in plan.tasks:
            try:
                self.repository.create_task(
                    task.id,
                    task.agent_id,
                    f"{task.title} — {task.detail}",
                )
            except Exception:
                # O plano pode ser regerado no mesmo dia; a task existente
                # continua válida e o estado do plano é o que importa.
                logger.debug("Tarefa de plano já existente: %s", task.id)
        self.repository.set_state(
            f"plano-{plan.day.isoformat()}",
            plan.to_dict(),
        )
        logger.debug("Plano de %s persistido com %d tarefa(s)", plan.day, plan.task_count)
        self.repository.set_state("plano-atual", plan.to_dict())

    def current_plan(self) -> dict[str, Any] | None:
        value = self.repository.get_state("plano-atual")
        return value if isinstance(value, dict) else None

    def plan_history(self, limit: int = 10) -> list[dict[str, Any]]:
        """Histórico dos planos gravados, do mais novo para o mais antigo."""

        import json

        from sqlmodel import Session, col, select

        from ..dados.models import AppStateRecord

        # Session (e não Connection): Connection não tem .exec() e quebrava sempre.
        with Session(self.repository.engine) as session:
            rows = session.exec(
                select(AppStateRecord)
                .where(col(AppStateRecord.key).startswith("plano-"))
                .where(AppStateRecord.key != "plano-atual")
            ).all()

        history: list[dict[str, Any]] = []
        for row in rows:
            try:
                payload = json.loads(row.value)
            except (TypeError, ValueError):
                continue
            if isinstance(payload, dict):
                history.append(payload)
        history.sort(key=lambda item: str(item.get("day", "")), reverse=True)
        return history[:limit]
