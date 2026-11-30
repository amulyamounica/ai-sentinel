import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import JSON, Float, Index, String, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


class Base(DeclarativeBase):
    pass


class Telemetry(Base):
    __tablename__ = "telemetry"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    time: Mapped[float] = mapped_column(Float)
    application: Mapped[str] = mapped_column(String)
    environment: Mapped[str] = mapped_column(String)
    source: Mapped[str] = mapped_column(String)
    kind: Mapped[str] = mapped_column(String)
    trace_id: Mapped[str | None] = mapped_column(String, index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    __table_args__ = (Index("ix_telemetry_time", "time"),)


class Incident(Base):
    __tablename__ = "incidents"
    id: Mapped[str] = mapped_column(String, primary_key=True)
    key: Mapped[str] = mapped_column(String, index=True)
    opened: Mapped[float] = mapped_column(Float, index=True)
    stage: Mapped[str] = mapped_column(String)
    evidence: Mapped[dict] = mapped_column(JSON)


class Audit(Base):
    __tablename__ = "audit"
    id: Mapped[int] = mapped_column(primary_key=True)
    time: Mapped[float] = mapped_column(Float)
    incident_id: Mapped[str | None] = mapped_column(String, index=True)
    action: Mapped[str] = mapped_column(String)
    detail: Mapped[dict] = mapped_column(JSON)


def open_database(url=None):
    url = url or os.getenv("SENTINEL_DATABASE_URL", "sqlite:///sentinel.db")
    if not url.startswith("sqlite:///"):
        raise ValueError("SENTINEL_DATABASE_URL must point to a local SQLite database")
    engine = create_engine(url)

    @event.listens_for(engine, "connect")
    def configure(connection, _):
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA busy_timeout=5000")

    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parent / "migrations"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    return engine, sessionmaker(engine, expire_on_commit=False)
