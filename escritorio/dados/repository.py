"""Repositório único para persistência.

A interface não grava diretamente no banco. O orquestrador trabalha em outra
thread e publica snapshots, evitando travamentos e simplify a vida futura.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from typing import Any, Iterable

from sqlalchemy.engine import Engine
from sqlmodel import Session, col, select

from .models import (
    AdMetric,
    AgentLog,
    AgentRecord,
    AppStateRecord,
    ChatMessage,
    CollectedAd,
    FinancialSnapshot,
    HardwareProfile,
    Interacao,
    Lead,
    NicheSignal,
    Offer,
    TaskRecord,
    DuracaoEtapa,
    SocialMediaItem,
    TestRun,
    TrendingTopic,
)


class Repository:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def seed_agents(self, agents: Iterable[dict[str, str]]) -> None:
        with Session(self.engine) as session:
            for item in agents:
                existing = session.get(AgentRecord, item["id"])
                if existing is None:
                    session.add(AgentRecord(**item))
                else:
                    existing.name = item["name"]
                    existing.role = item["role"]
            session.commit()

    def list_agents(self) -> list[AgentRecord]:
        with Session(self.engine) as session:
            return list(session.exec(select(AgentRecord).order_by(AgentRecord.name)))

    def get_agent(self, agent_id: str) -> AgentRecord | None:
        with Session(self.engine) as session:
            return session.get(AgentRecord, agent_id)

    def update_agent(
        self,
        agent_id: str,
        *,
        status: str | None = None,
        current_task: str | None = None,
        last_action: str | None = None,
        paused: bool | None = None,
    ) -> AgentRecord | None:
        with Session(self.engine) as session:
            agent = session.get(AgentRecord, agent_id)
            if agent is None:
                return None
            if status is not None:
                agent.status = status
            if current_task is not None:
                agent.current_task = current_task
            if last_action is not None:
                agent.last_action = last_action
            if paused is not None:
                agent.paused = paused
            agent.updated_at = datetime.now(timezone.utc)
            session.add(agent)
            session.commit()
            session.refresh(agent)
            session.expunge(agent)
            return agent

    def add_agent_log(self, agent_id: str, message: str, level: str = "INFO") -> None:
        with Session(self.engine) as session:
            # Garante que o agente existe antes de adicionar log (evita FK constraint)
            agent = session.get(AgentRecord, agent_id)
            if agent is None:
                agent = AgentRecord(id=agent_id, name=agent_id, role="Agente")
                session.add(agent)
                session.flush()  # Garante que o agente é persistido antes do log
            session.add(AgentLog(agent_id=agent_id, message=message, level=level))
            session.commit()

    def recent_agent_logs(self, agent_id: str, limit: int = 20) -> list[dict[str, str]]:
        with Session(self.engine) as session:
            statement = (
                select(AgentLog)
                .where(AgentLog.agent_id == agent_id)
                .order_by(AgentLog.id.desc())
                .limit(limit)
            )
            rows = list(session.exec(statement))
            return [
                {
                    "level": row.level,
                    "message": row.message,
                    "created_at": row.created_at.isoformat(),
                }
                for row in reversed(rows)
            ]

    def add_chat_message(
        self, role: str, content: str, source: str = "LOCAL"
    ) -> ChatMessage:
        with Session(self.engine) as session:
            message = ChatMessage(role=role, content=content, source=source)
            session.add(message)
            session.commit()
            session.refresh(message)
            session.expunge(message)
            return message

    def recent_chat_messages(self, limit: int = 20) -> list[ChatMessage]:
        with Session(self.engine) as session:
            statement = select(ChatMessage).order_by(ChatMessage.id.desc()).limit(limit)
            rows = list(session.exec(statement))
            rows.reverse()
            for row in rows:
                session.expunge(row)
            return rows

    def create_task(self, task_id: str, agent_id: str, prompt: str) -> None:
        with Session(self.engine) as session:
            # Garante o agente para não violar a FK de tasks.agent_id.
            if session.get(AgentRecord, agent_id) is None:
                session.add(AgentRecord(id=agent_id, name=agent_id, role="Agente"))
                session.flush()
            existing = session.get(TaskRecord, task_id)
            if existing is None:
                session.add(TaskRecord(id=task_id, agent_id=agent_id, prompt=prompt))
            else:
                existing.agent_id = agent_id
                existing.prompt = prompt
                session.add(existing)
            session.commit()

    def finish_task(self, task_id: str, status: str, result: str | None = None) -> None:
        with Session(self.engine) as session:
            task = session.get(TaskRecord, task_id)
            if task is None:
                return
            task.status = status
            task.result = result
            task.finished_at = datetime.now(timezone.utc)
            session.add(task)
            session.commit()

    def count_offers_found_today(self) -> int:
        today = date.today()
        with Session(self.engine) as session:
            start = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc)
            rows = session.exec(select(Offer).where(Offer.found_at >= start))
            return len(list(rows))

    def count_validated_offers(self) -> int:
        with Session(self.engine) as session:
            rows = session.exec(select(Offer).where(Offer.status == "VALIDADA"))
            return len(list(rows))

    def upsert_offer(self, offer: Offer) -> None:
        """Insere ou atualiza uma oferta.

        Trabalha com uma cópia solta do objeto para que o chamador nunca
        receba uma instância presa à sessão (DetachedInstanceError).
        """

        data = dict(offer.model_dump(exclude={"id"}))
        offer_id = offer.id
        with Session(self.engine) as session:
            stored = session.get(Offer, offer_id)
            if stored is None:
                session.add(Offer(id=offer_id, **data))
            else:
                for key, value in data.items():
                    setattr(stored, key, value)
                session.add(stored)
            session.commit()

    def active_test(self) -> TestRun | None:
        with Session(self.engine) as session:
            statement = (
                select(TestRun)
                .where(TestRun.status.in_(["PLANEJADO", "EM_ANDAMENTO", "PROMISSORA"]))
                .order_by(TestRun.started_at.desc())
                .limit(1)
            )
            result = session.exec(statement).first()
            if result:
                session.expunge(result)
            return result

    def financial_snapshot(self) -> FinancialSnapshot:
        with Session(self.engine) as session:
            result = session.exec(select(FinancialSnapshot).order_by(FinancialSnapshot.id.desc()).limit(1)).first()
            if result is None:
                result = FinancialSnapshot()
                session.add(result)
                session.commit()
                session.refresh(result)
            session.expunge(result)
            return result

    def save_financial_snapshot(self, snapshot: FinancialSnapshot) -> None:
        with Session(self.engine) as session:
            snapshot.id = None
            snapshot.created_at = datetime.now(timezone.utc)
            session.add(snapshot)
            session.commit()

    def save_hardware_profile(self, profile: HardwareProfile) -> None:
        with Session(self.engine) as session:
            stored = session.get(HardwareProfile, profile.id)
            if stored is None:
                session.add(profile)
            else:
                stored.ram_gb = profile.ram_gb
                stored.vram_gb = profile.vram_gb
                stored.gpu_name = profile.gpu_name
                stored.recommended_model = profile.recommended_model
                stored.selected_model = profile.selected_model
            session.commit()

    def hardware_profile(self) -> HardwareProfile | None:
        with Session(self.engine) as session:
            result = session.get(HardwareProfile, "pc-atual")
            if result:
                session.expunge(result)
            return result

    def set_state(self, key: str, value: Any) -> None:
        encoded = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        with Session(self.engine) as session:
            state = session.get(AppStateRecord, key)
            if state is None:
                session.add(AppStateRecord(key=key, value=encoded))
            else:
                state.value = encoded
                state.updated_at = datetime.now(timezone.utc)
                session.add(state)
            session.commit()

    def get_state(self, key: str, default: Any = None) -> Any:
        with Session(self.engine) as session:
            state = session.get(AppStateRecord, key)
            if state is None:
                return default
            try:
                return json.loads(state.value)
            except json.JSONDecodeError:
                return state.value

    # ===== COLETAS =====
    def upsert_collected_ad(self, ad: CollectedAd) -> None:
        with Session(self.engine) as session:
            stored = session.get(CollectedAd, ad.id)
            if stored is None:
                session.add(ad)
            else:
                for key, value in ad.model_dump(exclude={"id"}).items():
                    setattr(stored, key, value)
                session.add(stored)
            session.commit()

    def list_unprocessed_ads(self, limit: int = 500) -> list[CollectedAd]:
        with Session(self.engine) as session:
            statement = (
                select(CollectedAd)
                .where(col(CollectedAd.processed).is_(False))
                .order_by(CollectedAd.collected_at.desc())
                .limit(limit)
            )
            rows = list(session.exec(statement))
            for row in rows:
                session.expunge(row)
            return rows

    def mark_ads_processed(self, ad_ids: list[str]) -> None:
        with Session(self.engine) as session:
            for ad_id in ad_ids:
                ad = session.get(CollectedAd, ad_id)
                if ad:
                    ad.processed = True
                    session.add(ad)
            session.commit()

    def count_ads_today(self, source: str | None = None) -> int:
        today = date.today()
        with Session(self.engine) as session:
            start = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc)
            statement = select(CollectedAd).where(CollectedAd.collected_at >= start)
            if source:
                statement = statement.where(CollectedAd.source == source)
            return len(list(session.exec(statement)))

    # ===== SINAIS DE NICHO =====
    def upsert_niche_signal(self, signal: NicheSignal) -> None:
        with Session(self.engine) as session:
            stored = session.get(NicheSignal, signal.id)
            if stored is None:
                session.add(signal)
            else:
                for key, value in signal.model_dump(exclude={"id"}).items():
                    setattr(stored, key, value)
                session.add(stored)
            session.commit()

    def list_niche_signals(self, min_heat: float = 0.0, limit: int = 50) -> list[NicheSignal]:
        with Session(self.engine) as session:
            statement = (
                select(NicheSignal)
                .where(NicheSignal.heat_score >= min_heat)
                .order_by(NicheSignal.heat_score.desc(), NicheSignal.last_updated.desc())
                .limit(limit)
            )
            rows = list(session.exec(statement))
            for row in rows:
                session.expunge(row)
            return rows

    def get_top_niches(self, limit: int = 10) -> list[NicheSignal]:
        return self.list_niche_signals(min_heat=10.0, limit=limit)

    # ===== TRENDING TOPICS =====
    def upsert_trending_topic(self, topic: TrendingTopic) -> None:
        with Session(self.engine) as session:
            stored = session.get(TrendingTopic, topic.id)
            if stored is None:
                session.add(topic)
            else:
                for key, value in topic.model_dump(exclude={"id"}).items():
                    setattr(stored, key, value)
                session.add(stored)
            session.commit()

    def list_trending_topics(self, commercial_only: bool = False, limit: int = 50) -> list[TrendingTopic]:
        with Session(self.engine) as session:
            statement = select(TrendingTopic).order_by(TrendingTopic.growth_pct.desc(), TrendingTopic.collected_at.desc()).limit(limit)
            if commercial_only:
                statement = statement.where(col(TrendingTopic.commercial_intent).is_(True))
            rows = list(session.exec(statement))
            for row in rows:
                session.expunge(row)
            return rows

    # ===== AD METRICS (Importador) =====
    def upsert_ad_metric(self, metric: AdMetric) -> None:
        with Session(self.engine) as session:
            # Verificar duplicata por row_hash
            existing = session.exec(select(AdMetric).where(AdMetric.row_hash == metric.row_hash)).first()
            if existing:
                return  # Já existe, ignora
            session.add(metric)
            session.commit()

    def bulk_upsert_ad_metrics(self, metrics: list[AdMetric]) -> tuple[int, int, int]:
        """Importação em lote. Retorna (importados, duplicados, erros).

        Cria novas instâncias AdMetric para evitar problemas com objetos detached.
        """
        imported = 0
        duplicates = 0
        errors = 0
        with Session(self.engine) as session:
            for metric in metrics:
                try:
                    existing = session.exec(select(AdMetric).where(AdMetric.row_hash == metric.row_hash)).first()
                    if existing:
                        duplicates += 1
                        continue
                    # Cria nova instância para evitar problemas com objetos detached
                    new_metric = AdMetric(
                        data=metric.data,
                        campanha=metric.campanha,
                        conjunto=metric.conjunto,
                        anuncio=metric.anuncio,
                        gasto=metric.gasto,
                        impressoes=metric.impressoes,
                        cliques=metric.cliques,
                        compras=metric.compras,
                        receita=metric.receita,
                        plays_3s=metric.plays_3s,
                        fonte=metric.fonte,
                        arquivo_origem=metric.arquivo_origem,
                        row_hash=metric.row_hash,
                    )
                    session.add(new_metric)
                    imported += 1
                except Exception:
                    errors += 1
            session.commit()
        return imported, duplicates, errors

    def get_ad_metrics_summary(self, days: int = 7) -> dict[str, Any]:
        """Resumo agregado para o dashboard."""
        from datetime import timedelta
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        with Session(self.engine) as session:
            statement = select(AdMetric).where(AdMetric.data >= cutoff)
            rows = list(session.exec(statement))

        if not rows:
            return {
                "gasto_total": 0.0,
                "cpa_medio_7d": 0.0,
                "roas_7d": 0.0,
                "impressoes_total": 0,
                "cliques_total": 0,
                "compras_total": 0,
                "receita_total": 0.0,
            }

        gasto_total = sum(r.gasto for r in rows)
        compras_total = sum(r.compras for r in rows)
        receita_total = sum(r.receita for r in rows)
        impressoes_total = sum(r.impressoes for r in rows)
        cliques_total = sum(r.cliques for r in rows)

        cpa_medio = gasto_total / compras_total if compras_total > 0 else 0.0
        roas = receita_total / gasto_total if gasto_total > 0 else 0.0

        return {
            "gasto_total": round(gasto_total, 2),
            "cpa_medio_7d": round(cpa_medio, 2),
            "roas_7d": round(roas, 2),
            "impressoes_total": impressoes_total,
            "cliques_total": cliques_total,
            "compras_total": compras_total,
            "receita_total": round(receita_total, 2),
        }

    def get_ad_metrics_for_analysis(self, min_gasto: float = 0.0, days: int = 30) -> list[AdMetric]:
        """Retorna métricas para o Analista processar."""
        from datetime import timedelta
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        with Session(self.engine) as session:
            statement = select(AdMetric).where(
                AdMetric.data >= cutoff,
                AdMetric.gasto >= min_gasto,
            ).order_by(AdMetric.data.desc())
            rows = list(session.exec(statement))
            for row in rows:
                session.expunge(row)
            return rows

    def resumo_funil(self, dias: int = 7) -> dict[str, Any] | None:
        """Soma das métricas importadas nos últimos ``dias``.

        Devolve ``None`` quando não há nenhuma métrica importada: o painel mostra
        "—" e o caminho para importar, nunca zeros inventados. Taxas e CPA/ROAS
        ficam ``None`` quando o denominador é zero.
        """
        from datetime import timedelta

        agora = datetime.now(timezone.utc)
        corte = agora - timedelta(days=dias)
        hoje = agora.date()
        metricas = self.get_ad_metrics_for_analysis(min_gasto=0.0, days=dias)
        if not metricas:
            return None
        impressoes = sum(m.impressoes for m in metricas)
        cliques = sum(m.cliques for m in metricas)
        compras = sum(m.compras for m in metricas)
        gasto = sum(m.gasto for m in metricas)
        receita = sum(m.receita for m in metricas)
        gasto_hoje = sum(m.gasto for m in metricas if m.data.date() == hoje)

        def taxa(a: float, b: float) -> float | None:
            return a / b if b else None

        return {
            "dias": dias,
            "desde": corte.date().isoformat(),
            "impressoes": impressoes,
            "cliques": cliques,
            "compras": compras,
            "gasto": gasto,
            "receita": receita,
            "gasto_hoje": gasto_hoje,
            "ctr": taxa(cliques, impressoes),
            "conversao": taxa(compras, cliques),
            "cpa": taxa(gasto, compras),
            "roas": taxa(receita, gasto),
        }

    # ===== CRM MÍNIMO =====
    ETAPAS_LEAD = ["NOVO", "QUALIFICADO", "CALL_MARCADA", "COMPARECEU", "PROPOSTA", "GANHO", "PERDIDO"]

    def create_lead(self, lead: Lead) -> Lead:
        with Session(self.engine) as session:
            session.add(lead)
            session.commit()
            session.refresh(lead)
            session.expunge(lead)
            return lead

    def get_lead(self, lead_id: int) -> Lead | None:
        with Session(self.engine) as session:
            lead = session.get(Lead, lead_id)
            if lead:
                session.expunge(lead)
            return lead

    def update_lead(self, lead_id: int, **kwargs) -> Lead | None:
        with Session(self.engine) as session:
            lead = session.get(Lead, lead_id)
            if not lead:
                return None
            for key, value in kwargs.items():
                if hasattr(lead, key):
                    setattr(lead, key, value)
            lead.atualizado_em = datetime.now(timezone.utc)
            session.add(lead)
            session.commit()
            session.refresh(lead)
            session.expunge(lead)
            return lead

    def delete_lead(self, lead_id: int) -> bool:
        """Remove lead e suas interações (LGPD)."""
        with Session(self.engine) as session:
            lead = session.get(Lead, lead_id)
            if not lead:
                return False
            # Deletar interações primeiro (FK)
            interacoes = session.exec(select(Interacao).where(Interacao.lead_id == lead_id)).all()
            for i in interacoes:
                session.delete(i)
            session.delete(lead)
            session.commit()
            return True

    def list_leads(self, etapa: str | None = None, limit: int = 100) -> list[Lead]:
        with Session(self.engine) as session:
            statement = select(Lead).order_by(Lead.criado_em.desc()).limit(limit)
            if etapa:
                statement = statement.where(Lead.etapa == etapa)
            rows = list(session.exec(statement))
            for row in rows:
                session.expunge(row)
            return rows

    def count_leads_by_etapa(self) -> dict[str, int]:
        with Session(self.engine) as session:
            counts = {}
            for etapa in self.ETAPAS_LEAD:
                counts[etapa] = len(list(session.exec(select(Lead).where(Lead.etapa == etapa))))
            return counts

    def add_interacao(self, interacao: Interacao) -> Interacao:
        with Session(self.engine) as session:
            session.add(interacao)
            session.commit()
            session.refresh(interacao)
            session.expunge(interacao)
            return interacao

    def get_interacoes_lead(self, lead_id: int, limit: int = 50) -> list[Interacao]:
        with Session(self.engine) as session:
            statement = select(Interacao).where(Interacao.lead_id == lead_id).order_by(Interacao.data.desc()).limit(limit)
            rows = list(session.exec(statement))
            for row in rows:
                session.expunge(row)
            return rows

    def get_funil_resumo(self) -> dict[str, Any]:
        """Resumo do funil para o comando /funil."""
        counts = self.count_leads_by_etapa()
        total = sum(counts.values())
        # Taxas de conversão entre etapas
        taxas = {}
        etapas = self.ETAPAS_LEAD
        for i in range(len(etapas) - 1):
            atual = counts.get(etapas[i], 0)
            prox = counts.get(etapas[i + 1], 0)
            if atual > 0:
                taxas[f"{etapas[i]} → {etapas[i + 1]}"] = round(prox / atual * 100, 1)
            else:
                taxas[f"{etapas[i]} → {etapas[i + 1]}"] = 0.0

        return {
            "total_leads": total,
            "por_etapa": counts,
            "taxas_conversao": taxas,
        }

    # ===== Duração das etapas do pipeline (previsão "1ª oferta em") =====

    def registrar_duracao_etapa(self, etapa: str, duracao_s: float, *, sucesso: bool = True) -> None:
        with Session(self.engine) as session:
            session.add(DuracaoEtapa(etapa=etapa, duracao_s=max(0.0, float(duracao_s)), sucesso=sucesso))
            session.commit()

    def historico_etapas(self, limite: int = 10) -> dict[str, list[float]]:
        """Últimas ``limite`` durações com sucesso de cada etapa, da mais antiga para a mais nova."""
        saida: dict[str, list[float]] = {}
        with Session(self.engine) as session:
            etapas = session.exec(select(DuracaoEtapa.etapa).distinct()).all()
            for etapa in etapas:
                linhas = session.exec(
                    select(DuracaoEtapa.duracao_s)
                    .where(DuracaoEtapa.etapa == etapa, col(DuracaoEtapa.sucesso).is_(True))
                    .order_by(col(DuracaoEtapa.criado_em).desc(), col(DuracaoEtapa.id).desc())
                    .limit(limite)
                ).all()
                saida[etapa] = list(reversed([float(x) for x in linhas]))
        return saida

    # ===== COLETAS PARA PIPELINE REAL =====
    def get_real_candidates(self, limit: int = 50) -> list[CollectedAd]:
        """Retorna anúncios reais não processados, ordenados por evidência (mais anúncios do mesmo anunciante primeiro)."""
        with Session(self.engine) as session:
            statement = (
                select(CollectedAd)
                .where(col(CollectedAd.processed).is_(False))
                .order_by(CollectedAd.collected_at.desc())
                .limit(limit * 3)  # pega mais para agrupar
            )
            rows = list(session.exec(statement))
            for row in rows:
                session.expunge(row)
            return rows

    def get_niche_signals_for_scoring(self, min_heat: float = 10.0) -> list[NicheSignal]:
        """Retorna sinais de nicho quentes para enriquecer o score."""
        return self.list_niche_signals(min_heat=min_heat, limit=20)

    # ===== Agente Social Media =====

    def upsert_social_media_item(self, item: SocialMediaItem) -> SocialMediaItem:
        with Session(self.engine) as session:
            existente = session.get(SocialMediaItem, item.id)
            if existente is None:
                session.add(item)
                session.commit()
                session.refresh(item)
                session.expunge(item)
                return item

            for campo in (
                "formato",
                "tema",
                "status",
                "eh_afiliado",
                "palavra_cta",
                "link",
                "midia_path",
                "avisos",
                "conteudo",
                "relatorio_md",
                "relatorio_json",
            ):
                setattr(existente, campo, getattr(item, campo))
            existente.atualizado_em = datetime.now(timezone.utc)
            session.add(existente)
            session.commit()
            session.refresh(existente)
            session.expunge(existente)
            return existente

    def get_social_media_item(self, item_id: str) -> SocialMediaItem | None:
        with Session(self.engine) as session:
            item = session.get(SocialMediaItem, item_id)
            if item is not None:
                session.expunge(item)
            return item

    def list_social_media_items(
        self,
        status: str | None = None,
        formato: str | None = None,
        limit: int = 50,
    ) -> list[SocialMediaItem]:
        with Session(self.engine) as session:
            statement = select(SocialMediaItem).order_by(SocialMediaItem.criado_em.desc()).limit(limit)
            if status:
                statement = statement.where(SocialMediaItem.status == status)
            if formato:
                statement = statement.where(SocialMediaItem.formato == formato)
            rows = list(session.exec(statement))
            for row in rows:
                session.expunge(row)
            return rows
