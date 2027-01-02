"""SQLAlchemy models and engine factory. Standard SQL only (SQLite now, Postgres later)."""

from __future__ import annotations

import contextvars
import os
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DATABASE_URL = "sqlite:///edge.db"


# How many statements the current request has sent, in a list of one number (api.py).
db_calls: contextvars.ContextVar = contextvars.ContextVar("edge_db_calls", default=None)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    org_name: Mapped[str] = mapped_column(String(255), index=True)
    principal_name: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    current_stage: Mapped[str | None] = mapped_column(String(255), nullable=True)
    current_agent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    review_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    # How the analysis ended (edge/endings.py). fail_reason is a key of FAIL_TEXT.
    fail_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    failed_agent: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # run_errors.id
    available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    stop_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    stopped_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    state_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class RunStep(Base):
    __tablename__ = "run_steps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    agent: Mapped[str] = mapped_column(String(64))
    tool: Mapped[str] = mapped_column(String(128))
    detail: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(32))
    data_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # structured fields
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RunArtifact(Base):
    __tablename__ = "run_artifacts"
    __table_args__ = (UniqueConstraint("run_id", "kind", name="uq_run_artifact_kind"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    kind: Mapped[str] = mapped_column(String(64))
    data_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RunError(Base):
    __tablename__ = "run_errors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    stage: Mapped[str] = mapped_column(String(128))
    agent: Mapped[str] = mapped_column(String(128))
    error_type: Mapped[str] = mapped_column(String(128))
    message: Mapped[str] = mapped_column(Text)
    is_rate_limit: Mapped[bool] = mapped_column(Boolean, default=False)
    traceback: Mapped[str] = mapped_column(Text, default="")
    context_json: Mapped[str] = mapped_column(Text, default="{}")
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ToolLog(Base):
    __tablename__ = "tool_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), index=True)
    agent_name: Mapped[str] = mapped_column(String(128))
    tool_name: Mapped[str] = mapped_column(String(128))
    time_started: Mapped[str] = mapped_column(String(64))
    time_ended: Mapped[str] = mapped_column(String(64))
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    tool_output: Mapped[str] = mapped_column(Text)


class Upload(Base):
    __tablename__ = "uploads"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    run_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    original_name: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str] = mapped_column(String(255))
    path: Mapped[str] = mapped_column(Text)
    size_bytes: Mapped[int] = mapped_column(Integer)
    content_sha256: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    side: Mapped[str | None] = mapped_column(String(16), nullable=True)  # company | prospect
    pages: Mapped[int | None] = mapped_column(Integer, nullable=True)  # null for a text file
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RunSource(Base):
    """Text a tool returned during a run, stored so claims can be verified against it."""

    __tablename__ = "run_sources"
    __table_args__ = (UniqueConstraint("run_id", "source_id", name="uq_run_source_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    source_id: Mapped[str] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(64))
    text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RunProfile(Base):
    """Typed profile used by the rule-based dimensions of a rubric-v1 run (before decision
    0012), one row per side. Written no more; the table is kept for those runs' records
    (migrations are never destructive)."""

    __tablename__ = "run_profiles"
    __table_args__ = (UniqueConstraint("run_id", "side", name="uq_run_profile_side"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    side: Mapped[str] = mapped_column(String(16))  # principal | client
    profile_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DocChunk(Base):
    """A document chunk and its embedding (decision 0007: replaces Chroma). scope is the
    run id and side says whose file it came from (company or prospect; rows from before
    migration 0008 have none and read as prospect)."""

    __tablename__ = "doc_chunks"
    __table_args__ = (UniqueConstraint("scope", "chunk_id", name="uq_doc_chunk_scope_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    scope: Mapped[str] = mapped_column(String(36), index=True)
    side: Mapped[str | None] = mapped_column(String(16), nullable=True)
    chunk_id: Mapped[str] = mapped_column(String(64))
    filename: Mapped[str] = mapped_column(String(255))
    chunk_index: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    embedding_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Decision(Base):
    """The human approval decision for a run (one per run)."""

    __tablename__ = "decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(36), unique=True)
    decision: Mapped[str] = mapped_column(String(16))  # approve | reject
    actor: Mapped[str] = mapped_column(String(100))
    reason: Mapped[str] = mapped_column(Text, default="")
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    verdict: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class AuditEntry(Base):
    """Append-only audit log of decisions and their consequences (CRM push)."""

    __tablename__ = "audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    event: Mapped[str] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(100), default="")
    detail_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class OAuthState(Base):
    """A single-use OAuth `state` for one run's Zoho login. Only its hash is stored."""

    __tablename__ = "oauth_states"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    state_hash: Mapped[str] = mapped_column(String(64), unique=True)
    run_id: Mapped[str] = mapped_column(String(36))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ApiCache(Base):
    """Cached external responses (search, news, LLM). Key = sha256 of the request."""

    __tablename__ = "api_cache"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32))
    request_json: Mapped[str] = mapped_column(Text)
    response_json: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ApiUsage(Base):
    """One row per try of an external call (or cache hit): credits / LLM calls per run and
    node, and from migration 0008 how the try went. wait_seconds is the wait after a failed
    try, before the next one. detail_json never holds prompts, replies or page text."""

    __tablename__ = "api_usage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    provider: Mapped[str] = mapped_column(String(32), index=True)
    node: Mapped[str] = mapped_column(String(64))
    kind: Mapped[str] = mapped_column(String(32))
    units: Mapped[int] = mapped_column(Integer, default=0)
    cached: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    attempt: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str | None] = mapped_column(String(16), nullable=True)  # ok|failed|cached
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    wait_seconds: Mapped[float | None] = mapped_column(Float, nullable=True)
    error_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # run_errors.id
    detail_json: Mapped[str | None] = mapped_column(Text, nullable=True)


def database_url() -> str:
    """DATABASE_URL, with relative SQLite paths resolved against the repo root so the
    API process and the MCP tool subprocess always open the same file."""
    url = os.getenv("DATABASE_URL", "").strip() or DEFAULT_DATABASE_URL
    # Hosts (Neon, Render) hand out postgres:// or postgresql:// URLs; SQLAlchemy would
    # pick psycopg2 for those, which is not installed. Use psycopg (v3).
    for scheme in ("postgres://", "postgresql://"):
        if url.startswith(scheme):
            url = "postgresql+psycopg://" + url[len(scheme) :]
    prefix = "sqlite:///"
    if url.startswith(prefix) and not url.startswith("sqlite:////"):
        path = url[len(prefix) :]
        if path and path != ":memory:" and not os.path.isabs(path):
            url = prefix + os.path.join(BASE_DIR, path).replace("\\", "/")
    return url


def make_engine(url: str | None = None) -> Engine:
    url = url or database_url()
    kwargs: dict = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    else:
        # Neon closes idle connections and scales to zero: test each connection before
        # use and replace connections older than 5 minutes. Keep the pool small.
        kwargs.update(pool_pre_ping=True, pool_recycle=300, pool_size=3, max_overflow=2)
    engine = create_engine(url, future=True, **kwargs)

    @event.listens_for(engine, "before_cursor_execute")
    def _count(*_args):
        count = db_calls.get()
        if count is not None:
            count[0] += 1

    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(dbapi_conn, _record):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.close()

    return engine
