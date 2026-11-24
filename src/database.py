"""Configuração do banco assíncrono e modelos de dados do ChatBot."""

import hashlib
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, AsyncIterator

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Index,
    Integer,
    JSON,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


# Resolve o arquivo a partir deste módulo, independentemente do diretório de execução.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_FILE = PROJECT_ROOT / "database.db"
DEFAULT_DATABASE_URL = f"sqlite+aiosqlite:///{DEFAULT_DB_FILE.as_posix()}"

raw_database_url = os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)
if raw_database_url.startswith("sqlite:///") and not raw_database_url.startswith("sqlite+aiosqlite:///"):
    DATABASE_URL = raw_database_url.replace("sqlite:///", "sqlite+aiosqlite:///", 1)
else:
    DATABASE_URL = raw_database_url

engine = create_async_engine(DATABASE_URL)
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    """Classe base para os modelos SQLAlchemy da aplicação."""


class ChatMessage(Base):
    """Mensagem individual associada a uma conversa persistente."""

    __tablename__ = "chat_messages"
    __table_args__ = (
        Index("ix_chat_messages_conversation_created", "conversation_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class UserSession(Base):
    """Metadados de sessões de usuário, mapeando JWTs a IDs de conversas."""

    __tablename__ = "users_sessions"
    __table_args__ = (
        Index("ix_users_sessions_jwt_conversation", "jwt_hash", "conversation_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    jwt_token: Mapped[str] = mapped_column(Text, nullable=False)
    jwt_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    conversation_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    user_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    session_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    def __init__(self, **kwargs: Any) -> None:
        if "jwt_token" in kwargs and "jwt_hash" not in kwargs and kwargs["jwt_token"]:
            kwargs["jwt_hash"] = hashlib.sha256(kwargs["jwt_token"].encode("utf-8")).hexdigest()
        super().__init__(**kwargs)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "jwt_hash": self.jwt_hash,
            "conversation_id": self.conversation_id,
            "user_id": self.user_id,
            "metadata": self.session_metadata,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "expires_at": self.expires_at.isoformat() if self.expires_at else None,
            "is_active": self.is_active,
        }


class UsageLog(Base):
    """Logs de uso da aplicação (endpoints acessados, tempo de resposta, métricas de tokens)."""

    __tablename__ = "usage_logs"
    __table_args__ = (
        Index("ix_usage_logs_endpoint_created", "endpoint", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    endpoint: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_time_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    tokens_used: Mapped[int | None] = mapped_column(Integer, nullable=True)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "conversation_id": self.conversation_id,
            "endpoint": self.endpoint,
            "method": self.method,
            "status_code": self.status_code,
            "response_time_ms": self.response_time_ms,
            "tokens_used": self.tokens_used,
            "details": self.details,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Metric(Base):
    """Métricas operacionais e de negócio registradas pelo sistema."""

    __tablename__ = "metrics"
    __table_args__ = (
        Index("ix_metrics_name_timestamp", "name", "timestamp"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    metric_type: Mapped[str] = mapped_column(String(50), nullable=False, default="counter")
    value: Mapped[float] = mapped_column(Float, nullable=False)
    labels: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "metric_type": self.metric_type,
            "value": self.value,
            "labels": self.labels,
            "timestamp": self.timestamp.isoformat() if self.timestamp else None,
        }


CACHE_DOMAINS = ("account", "users", "tickets", "articles", "categories", "timeline")
CACHE_TABLES = {
    domain: Table(
        f"cache_{domain}",
        Base.metadata,
        Column("id", Integer, primary_key=True, autoincrement=True),
        Column("source_key", String(255), nullable=True),
        Column("data", JSON, nullable=False),
        UniqueConstraint("source_key", name=f"uq_cache_{domain}_source_key"),
    )
    for domain in CACHE_DOMAINS
}


async def init_db() -> None:
    """Cria as tabelas mapeadas que ainda não existem."""
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """Fornece uma sessão por operação e a fecha ao terminar."""
    async with AsyncSessionLocal() as session:
        yield session
