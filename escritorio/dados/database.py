"""Criação segura do banco SQLite local."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine, select

# Importar todos os models para registrar no metadata antes do create_all
from .models import (
    AdMetric,
    AgentLog,
    AgentRecord,
    AppStateRecord,
    ChatMessage,
    ChamadaIA,
    CollectedAd,
    FinancialSnapshot,
    HardwareProfile,
    Interacao,
    Lead,
    NicheSignal,
    Offer,
    SaldoProvedor,
    SocialMediaItem,
    TaskRecord,
    TestRun,
    TrendingTopic,
)


def create_database(db_path: Path) -> Engine:
    """Cria o banco, aplica WAL e garante as tabelas iniciais."""

    db_path.parent.mkdir(parents=True, exist_ok=True)
    url = f"sqlite:///{db_path.as_posix()}"
    engine = create_engine(
        url,
        connect_args={"check_same_thread": False, "timeout": 30},
        pool_pre_ping=True,
    )

    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(dbapi_connection, _connection_record) -> None:  # type: ignore[no-untyped-def]
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=30000")
        cursor.close()

    SQLModel.metadata.create_all(engine)
    with Session(engine) as session:
        if session.get(AgentRecord, "diretor") is None:
            session.add(
                AgentRecord(
                    id="diretor",
                    name="Diretor",
                    role="Orquestrador",
                    current_task="Aguardando o primeiro pedido",
                    last_action="Escritório aberto",
                )
            )
        if session.exec(select(FinancialSnapshot).limit(1)).first() is None:
            session.add(FinancialSnapshot())
        session.commit()
    return engine


def session_scope(engine: Engine) -> Session:
    """Cria uma sessão; deve ser usada com ``with``."""

    return Session(engine)
