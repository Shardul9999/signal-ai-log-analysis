from datetime import datetime
from uuid import UUID
from sqlalchemy import DateTime, Float, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from pgvector.sqlalchemy import Vector


class Base(DeclarativeBase):
    pass


class Log(Base):
    __tablename__ = "logs"
    __table_args__ = {"postgresql_partition_by": "RANGE (timestamp)"}
    id: Mapped[UUID] = mapped_column(PGUUID, primary_key=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    service: Mapped[str] = mapped_column(String(80), index=True)
    environment: Mapped[str] = mapped_column(String(40))
    severity: Mapped[str] = mapped_column(String(10))
    message: Mapped[str] = mapped_column(Text)
    endpoint: Mapped[str] = mapped_column(String(160))
    latency_ms: Mapped[float] = mapped_column(Float)
    status_code: Mapped[int] = mapped_column(Integer)


class Receipt(Base):
    __tablename__ = "receipts"
    stage: Mapped[str] = mapped_column(String(30), primary_key=True)
    event_id: Mapped[UUID] = mapped_column(PGUUID, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Cluster(Base):
    __tablename__ = "clusters"
    __table_args__ = (UniqueConstraint("service", "environment", "fingerprint", "embedding_model"),)
    id: Mapped[UUID] = mapped_column(PGUUID, primary_key=True)
    service: Mapped[str] = mapped_column(String(80), index=True)
    environment: Mapped[str] = mapped_column(String(40))
    fingerprint: Mapped[str] = mapped_column(String(64))
    embedding_model: Mapped[str] = mapped_column(String(120))
    centroid: Mapped[list] = mapped_column(Vector(1536))
    count: Mapped[int] = mapped_column(Integer, default=1)
    example: Mapped[str] = mapped_column(Text)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Incident(Base):
    __tablename__ = "incidents"
    id: Mapped[UUID] = mapped_column(PGUUID, primary_key=True)
    service: Mapped[str] = mapped_column(String(80), index=True)
    environment: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(30))
    group_key: Mapped[str] = mapped_column(String(180), index=True)
    status: Mapped[str] = mapped_column(String(20), default="open")
    severity: Mapped[str] = mapped_column(String(10))
    count: Mapped[int] = mapped_column(Integer, default=1)
    first_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    summary: Mapped[dict] = mapped_column(JSONB, default=dict)
    notification_status: Mapped[str] = mapped_column(String(20), default="pending")
    summary_ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Outbox(Base):
    __tablename__ = "outbox"
    id: Mapped[UUID] = mapped_column(PGUUID, primary_key=True)
    topic: Mapped[str] = mapped_column(String(80))
    key: Mapped[str] = mapped_column(String(120))
    payload: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
