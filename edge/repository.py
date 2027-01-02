"""Run repository: every piece of run state, keyed by run_id.

Callers depend on the RunRepository protocol, not on SQLAlchemy.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import threading
import uuid
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from edge.db import (
    ApiCache,
    ApiUsage,
    AuditEntry,
    Decision,
    DocChunk,
    OAuthState,
    Run,
    RunArtifact,
    RunError,
    RunSource,
    RunStep,
    ToolLog,
    Upload,
    make_engine,
    utcnow,
)
from edge.errors import public_message
from edge.failures import FAIL_TEXT

logger = logging.getLogger("edge")

ACTIVE_STATUSES = ("queued", "running")
# What an analysis can end as. Later statuses (approved, completed, rejected) belong to the
# human decision (edge/graph.py).
END_STATUSES = ("awaiting_approval", "failed", "stopped")
COMPANY, PROSPECT = "company", "prospect"  # whose file an upload or a chunk is
SIDES = (COMPANY, PROSPECT)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _dumps(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, default=str)


VISIBILITY = "visibility"  # the run artifact holding the public-sample setting


class RunRepository(Protocol):
    def create_run(self, org_name: str, principal_name: str = "") -> str: ...
    def get_run(self, run_id: str) -> dict | None: ...
    def latest_run_for_org(self, org_name: str, run_ids: set[str] | None = None) -> dict | None: ...
    def list_run_heads(self, run_ids: set[str] | None = None) -> list[dict]: ...
    def runs_by_ids(self, run_ids: list[str]) -> list[dict]: ...
    def public_run_ids(self) -> set[str]: ...
    def is_public_sample(self, run_id: str) -> bool: ...
    def set_public_sample(self, run_id: str, public: bool) -> None: ...
    def has_active_run(self) -> bool: ...
    def update_run(self, run_id: str, **fields: Any) -> None: ...
    def set_state(self, run_id: str, state: dict) -> None: ...
    def get_state(self, run_id: str) -> dict: ...
    def start_run(self, run_id: str) -> bool: ...
    def end_run(self, run_id: str, status: str, **fields: Any) -> str | None: ...
    def request_stop(self, run_id: str, actor: str) -> datetime | None: ...
    def stop_requested(self, run_id: str) -> bool: ...
    def live(self, run_id: str) -> Any: ...
    def add_step(
        self,
        run_id: str,
        agent: str,
        tool: str,
        detail: str,
        kind: str,
        data: dict | None = None,
    ) -> None: ...
    def list_steps(self, run_id: str) -> list[dict]: ...
    def save_artifact(self, run_id: str, kind: str, data: Any) -> None: ...
    def get_artifact(self, run_id: str, kind: str) -> Any | None: ...
    def change_artifact(self, run_id: str, kind: str, change: Any) -> Any | None: ...
    def reading(self, run_id: str) -> Any: ...
    def add_tool_log(self, run_id: str, entry: dict) -> None: ...
    def list_tool_logs(self, run_id: str) -> list[dict]: ...
    def add_error(self, run_id: str | None, entry: dict) -> int: ...
    def list_errors(self, run_id: str) -> list[dict]: ...
    def note_tries(self, error_id: int, tries: int, waits: list) -> None: ...
    def resolve_error(self, error_id: int) -> None: ...
    def add_source(self, run_id: str, source_id: str, kind: str, text: str) -> None: ...
    def list_sources(self, run_id: str) -> dict[str, str]: ...
    def save_chunks(self, scope: str, side: str, chunks: list[dict]) -> None: ...
    def list_chunks(self, scope: str, side: str) -> list[dict]: ...
    def count_chunks(self, scope: str, side: str | None = None) -> int: ...
    def copy_chunks(self, from_scope: str, to_scope: str, side: str) -> int: ...
    def source_counts(self, run_id: str) -> dict[str, int]: ...
    def oauth_state_info(self, state: str) -> dict | None: ...
    def delete_chunks_before(self, before: datetime) -> int: ...
    def record_decision(
        self,
        run_id: str,
        decision: str,
        actor: str,
        reason: str = "",
        score: float | None = None,
        verdict: str | None = None,
    ) -> bool: ...
    def get_decision(self, run_id: str) -> dict | None: ...
    def add_audit(
        self, run_id: str, event: str, actor: str = "", detail: dict | None = None
    ) -> None: ...
    def list_audit(self, run_id: str) -> list[dict]: ...
    def list_audit_all(self, limit: int = 100, run_ids: set[str] | None = None) -> list[dict]: ...
    def artifacts_for(self, run_ids: list[str], kinds: tuple[str, ...]) -> dict: ...
    def states_for(self, run_ids: list[str]) -> dict[str, dict]: ...


class SqlRunRepository:
    def __init__(self, engine: Engine):
        self.engine = engine
        self._sessions = sessionmaker(bind=engine, expire_on_commit=False, future=True)

    # ── helpers ─────────────────────────────────────────────────────────────
    @contextmanager
    def reading(self, run_id: str):
        """A RunReads of this run, for the length of one answer."""
        with self.engine.connect() as conn, conn.begin():
            reader = SqlRunRepository(self.engine)
            reader._sessions = sessionmaker(bind=conn, expire_on_commit=False, future=True)
            yield RunReads(reader, run_id)

    def run_row(self, run_id: str) -> tuple[dict | None, str, dict | None]:
        """The run, its state (JSON text) and its decision, in one statement."""
        with self._session() as s:
            row = s.execute(
                select(Run, Decision)
                .outerjoin(Decision, Decision.run_id == Run.id)
                .where(Run.id == run_id)
            ).first()
            if row is None:
                return None, "{}", None
            run, decision = row
            return self._run_dict(run), run.state_json or "{}", self._decision_dict(decision)

    def artifact_texts(self, run_id: str) -> dict[str, str]:
        """Every artifact of a run as its JSON text, by kind."""
        with self._session() as s:
            return dict(
                s.execute(
                    select(RunArtifact.kind, RunArtifact.data_json).where(
                        RunArtifact.run_id == run_id
                    )
                )
                .tuples()
                .all()
            )

    def source_rows(self, run_id: str) -> list[tuple[str, str, str]]:
        """(source_id, kind, text) of every source of a run."""
        with self._session() as s:
            q = select(RunSource.source_id, RunSource.kind, RunSource.text)
            return [tuple(r) for r in s.execute(q.where(RunSource.run_id == run_id))]

    def _session(self) -> Session:
        return self._sessions()

    @staticmethod
    def _run_dict(r: Run) -> dict:
        return {
            "run_id": r.id,
            "org_name": r.org_name,
            "principal_name": r.principal_name,
            "status": r.status,
            "current_stage": r.current_stage,
            "current_agent": r.current_agent,
            "error_message": r.error_message,
            "review_status": r.review_status,
            "fail_reason": r.fail_reason,
            "failed_agent": r.failed_agent,
            "error_id": r.error_id,
            "available_at": _iso(r.available_at),
            "stop_requested_at": _iso(r.stop_requested_at),
            "stopped_by": r.stopped_by,
            "created_at": _iso(r.created_at),
            "updated_at": _iso(r.updated_at),
        }

    # ── runs ────────────────────────────────────────────────────────────────
    def create_run(self, org_name: str, principal_name: str = "") -> str:
        run_id = uuid.uuid4().hex
        with self._session() as s, s.begin():
            s.add(Run(id=run_id, org_name=org_name, principal_name=principal_name, status="queued"))
        return run_id

    def get_run(self, run_id: str) -> dict | None:
        with self._session() as s:
            r = s.get(Run, run_id)
            return self._run_dict(r) if r else None

    def latest_run_for_org(self, org_name: str, run_ids: set[str] | None = None) -> dict | None:
        """The org's latest run; with run_ids, the latest of those only."""
        if run_ids is not None and not run_ids:
            return None
        with self._session() as s:
            q = select(Run).where(Run.org_name == org_name)
            if run_ids is not None:
                q = q.where(Run.id.in_(run_ids))
            r = s.scalars(q.order_by(Run.created_at.desc(), Run.id.desc()).limit(1)).first()
            return self._run_dict(r) if r else None

    def list_runs(self, limit: int = 50, run_ids: set[str] | None = None) -> list[dict]:
        """Most recent runs first; with run_ids, only those."""
        if run_ids is not None and not run_ids:
            return []
        with self._session() as s:
            q = select(Run)
            if run_ids is not None:
                q = q.where(Run.id.in_(run_ids))
            rows = s.scalars(q.order_by(Run.created_at.desc(), Run.id.desc()).limit(limit)).all()
            return [self._run_dict(r) for r in rows]

    def list_run_heads(self, run_ids: set[str] | None = None) -> list[dict]:
        """Every run (with run_ids, only those), newest first, with only the fields
        the runs list pages on. No limit: paging happens on these (edge/run_list.py)."""
        if run_ids is not None and not run_ids:
            return []
        with self._session() as s:
            q = select(Run.id, Run.org_name, Run.principal_name, Run.status, Run.created_at)
            if run_ids is not None:
                q = q.where(Run.id.in_(run_ids))
            rows = s.execute(q.order_by(Run.created_at.desc(), Run.id.desc())).all()
        return [
            {
                "run_id": i,
                "org_name": o,
                "principal_name": p,
                "status": st,
                "created_at": _iso(c),
            }
            for i, o, p, st, c in rows
        ]

    def runs_by_ids(self, run_ids: list[str]) -> list[dict]:
        """Full run dicts for these ids, in the order given (unknown ids skipped)."""
        if not run_ids:
            return []
        with self._session() as s:
            found = {
                r.id: self._run_dict(r) for r in s.scalars(select(Run).where(Run.id.in_(run_ids)))
            }
        return [found[i] for i in run_ids if i in found]

    # ── public samples (owner, 2026-12-26) ──────────────────────────────────
    # A run is private unless the owner marks it as a public sample. The setting is an
    # artifact of kind VISIBILITY, so no schema change is needed and a run without one
    # (every run made before this) is private.
    def public_run_ids(self) -> set[str]:
        with self._session() as s:
            rows = s.execute(
                select(RunArtifact.run_id, RunArtifact.data_json).where(
                    RunArtifact.kind == VISIBILITY
                )
            ).all()
        return {rid for rid, data in rows if (json.loads(data) or {}).get("public_sample") is True}

    def is_public_sample(self, run_id: str) -> bool:
        return (self.get_artifact(run_id, VISIBILITY) or {}).get("public_sample") is True

    def set_public_sample(self, run_id: str, public: bool) -> None:
        self.save_artifact(run_id, VISIBILITY, {"public_sample": bool(public)})

    def count_runs_since(self, since: datetime) -> int:
        with self._session() as s:
            return int(
                s.scalar(select(func.count()).select_from(Run).where(Run.created_at >= since)) or 0
            )

    def has_active_run(self) -> bool:
        with self._session() as s:
            return (
                s.scalars(select(Run.id).where(Run.status.in_(ACTIVE_STATUSES)).limit(1)).first()
                is not None
            )

    def active_run(self) -> dict | None:
        with self._session() as s:
            r = s.scalars(select(Run).where(Run.status.in_(ACTIVE_STATUSES)).limit(1)).first()
            return self._run_dict(r) if r else None

    def active_runs(self) -> list[dict]:
        with self._session() as s:
            rows = s.scalars(select(Run).where(Run.status.in_(ACTIVE_STATUSES)))
            return [self._run_dict(r) for r in rows]

    def is_active(self, run_id: str) -> bool:
        with self._session() as s:
            return s.scalar(select(Run.status).where(Run.id == run_id)) in ACTIVE_STATUSES

    _UPDATABLE = {"status", "current_stage", "current_agent", "error_message", "review_status"}

    def update_run(self, run_id: str, **fields: Any) -> None:
        bad = set(fields) - self._UPDATABLE
        if bad:
            raise ValueError(f"Cannot update run fields: {sorted(bad)}")
        if fields.get("error_message") is not None:
            fields["error_message"] = public_message(fields["error_message"])
        with self._session() as s, s.begin():
            s.execute(update(Run).where(Run.id == run_id).values(updated_at=utcnow(), **fields))

    def set_state(self, run_id: str, state: dict) -> None:
        with self._session() as s, s.begin():
            s.execute(
                update(Run)
                .where(Run.id == run_id)
                .values(
                    state_json=_dumps(state),
                    current_agent=state.get("current_agent"),
                    updated_at=utcnow(),
                )
            )

    def get_state(self, run_id: str) -> dict:
        with self._session() as s:
            r = s.get(Run, run_id)
            return json.loads(r.state_json or "{}") if r else {}

    # ── how an analysis starts, stops and ends ──────────────────────────────
    def start_run(self, run_id: str) -> bool:
        """Mark a queued run as running; False if it has already ended."""
        with self._session() as s, s.begin():
            res = s.execute(
                update(Run)
                .where(Run.id == run_id, Run.status.in_(ACTIVE_STATUSES))
                .values(status="running", current_stage="initializing", updated_at=utcnow())
            )
            return bool(res.rowcount)

    def request_stop(self, run_id: str, actor: str) -> datetime | None:
        """Ask an active run to stop. Returns when it was first asked (a second request
        changes nothing), or None if the run ended without having been asked."""
        with self._session() as s, s.begin():
            s.execute(
                update(Run)
                .where(
                    Run.id == run_id,
                    Run.status.in_(ACTIVE_STATUSES),
                    Run.stop_requested_at.is_(None),
                )
                .values(stop_requested_at=utcnow(), stopped_by=actor)
            )
            at = s.scalar(select(Run.stop_requested_at).where(Run.id == run_id))
        return at.replace(tzinfo=timezone.utc) if at is not None and at.tzinfo is None else at

    def stop_requested(self, run_id: str) -> bool:
        with self._session() as s:
            return s.scalar(select(Run.stop_requested_at).where(Run.id == run_id)) is not None

    def end_run(
        self,
        run_id: str,
        status: str,
        *,
        fail_reason: str | None = None,
        failed_agent: str | None = None,
        error_id: int | None = None,
        available_at: datetime | None = None,
    ) -> str | None:
        """The one way an analysis ends, and only an active run can be ended. A stop that
        was asked for first always wins: the run is then "stopped", with one audit entry.
        Returns the final status, or None if the run had already ended."""
        if status not in END_STATUSES:
            raise ValueError(f"an analysis cannot end as {status!r}")
        if (status == "failed") != (fail_reason in FAIL_TEXT):
            raise ValueError(f"reason {fail_reason!r} does not fit status {status!r}")
        now = utcnow()
        active = (Run.id == run_id, Run.status.in_(ACTIVE_STATUSES))
        with self._session() as s, s.begin():
            if status != "stopped":
                res = s.execute(
                    update(Run)
                    .where(*active, Run.stop_requested_at.is_(None))
                    .values(
                        status=status,
                        current_stage=status,
                        fail_reason=fail_reason,
                        error_message=FAIL_TEXT.get(fail_reason),
                        failed_agent=failed_agent,
                        error_id=error_id,
                        available_at=available_at,
                        updated_at=now,
                    )
                )
                if res.rowcount:
                    return status
            res = s.execute(
                update(Run)
                .where(*active, Run.stop_requested_at.is_not(None))
                .values(status="stopped", current_stage="stopped", updated_at=now)
            )
            if not res.rowcount:
                return None
            run = s.get(Run, run_id)
            s.add(
                AuditEntry(
                    run_id=run_id,
                    event="stopped",
                    actor=run.stopped_by or "",
                    detail_json=_dumps({"requested_at": _iso(run.stop_requested_at)}),
                )
            )
            return "stopped"

    def live(self, run_id: str) -> LiveRun:
        """This repository as a running analysis writes to it."""
        return LiveRun(self, run_id)

    # ── steps ───────────────────────────────────────────────────────────────
    def add_step(
        self,
        run_id: str,
        agent: str,
        tool: str,
        detail: str,
        kind: str,
        data: dict | None = None,
    ) -> None:
        with self._session() as s, s.begin():
            s.add(
                RunStep(
                    run_id=run_id,
                    agent=agent,
                    tool=tool,
                    detail=detail,
                    kind=kind,
                    data_json=None if data is None else _dumps(data),
                )
            )

    def list_steps(self, run_id: str) -> list[dict]:
        with self._session() as s:
            rows = s.scalars(
                select(RunStep).where(RunStep.run_id == run_id).order_by(RunStep.id)
            ).all()
            return [
                {
                    "agent": r.agent,
                    "tool": r.tool,
                    "detail": r.detail,
                    "kind": r.kind,
                    "data": json.loads(r.data_json) if r.data_json else None,
                    "timestamp": _iso(r.created_at),
                }
                for r in rows
            ]

    # ── artifacts ───────────────────────────────────────────────────────────
    def save_artifact(self, run_id: str, kind: str, data: Any) -> None:
        with self._session() as s, s.begin():
            existing = s.scalars(
                select(RunArtifact).where(RunArtifact.run_id == run_id, RunArtifact.kind == kind)
            ).first()
            if existing:
                existing.data_json = _dumps(data)
            else:
                s.add(RunArtifact(run_id=run_id, kind=kind, data_json=_dumps(data)))

    def change_artifact(self, run_id: str, kind: str, change: Any) -> Any | None:
        """Save what `change(data)` returns for a stored artifact, in one transaction. None,
        and nothing saved, when there is no such artifact."""
        with self._session() as s, s.begin():
            row = s.scalars(
                select(RunArtifact).where(RunArtifact.run_id == run_id, RunArtifact.kind == kind)
            ).first()
            if row is None:
                return None
            data = change(json.loads(row.data_json))
            row.data_json = _dumps(data)
            return data

    def get_artifact(self, run_id: str, kind: str) -> Any | None:
        with self._session() as s:
            row = s.scalars(
                select(RunArtifact).where(RunArtifact.run_id == run_id, RunArtifact.kind == kind)
            ).first()
            return json.loads(row.data_json) if row else None

    # ── tool log ────────────────────────────────────────────────────────────
    def add_tool_log(self, run_id: str, entry: dict) -> None:
        with self._session() as s, s.begin():
            s.add(
                ToolLog(
                    run_id=run_id,
                    agent_name=str(entry.get("agent_name", "")),
                    tool_name=str(entry.get("tool_name", "")),
                    time_started=str(entry.get("time_started", "")),
                    time_ended=str(entry.get("time_ended", "")),
                    duration_ms=entry.get("duration_ms"),
                    tool_output=str(entry.get("tool_output", "")),
                )
            )

    def list_tool_logs(self, run_id: str) -> list[dict]:
        with self._session() as s:
            rows = s.scalars(select(ToolLog).where(ToolLog.run_id == run_id).order_by(ToolLog.id))
            return [
                {
                    "agent_name": r.agent_name,
                    "tool_name": r.tool_name,
                    "time_started": r.time_started,
                    "time_ended": r.time_ended,
                    "duration_ms": r.duration_ms,
                    "tool_output": r.tool_output,
                }
                for r in rows
            ]

    # ── errors ──────────────────────────────────────────────────────────────
    def add_error(self, run_id: str | None, entry: dict) -> int:
        """Store an error; returns its id."""
        with self._session() as s, s.begin():
            row = RunError(
                run_id=run_id,
                stage=str(entry.get("stage", "")),
                agent=str(entry.get("agent", "")),
                error_type=str(entry.get("error_type", "")),
                message=public_message(entry.get("error_message", "")),
                is_rate_limit=bool(entry.get("is_rate_limit", False)),
                traceback=str(entry.get("traceback", "")),
                context_json=_dumps(entry.get("context", {})),
            )
            s.add(row)
            s.flush()
            return row.id

    def list_errors(self, run_id: str) -> list[dict]:
        with self._session() as s:
            rows = s.scalars(
                select(RunError).where(RunError.run_id == run_id).order_by(RunError.id)
            )
            return [
                {
                    "error_id": r.id,
                    "timestamp": _iso(r.created_at),
                    "stage": r.stage,
                    "agent": r.agent,
                    "error_type": r.error_type,
                    "error_message": r.message,
                    "is_rate_limit": r.is_rate_limit,
                    "context": json.loads(r.context_json or "{}"),
                    "error_status": (
                        "error_recovered_successfully" if r.resolved else "process_terminated"
                    ),
                    "resolved": r.resolved,
                }
                for r in rows
            ]

    def note_tries(self, error_id: int, tries: int, waits: list) -> None:
        """The same problem happened again: how often it was tried, and the waits."""
        with self._session() as s, s.begin():
            row = s.get(RunError, error_id)
            if row is not None:
                context = json.loads(row.context_json or "{}")
                row.context_json = _dumps(context | {"tries": tries, "waits": waits})

    def resolve_error(self, error_id: int) -> None:
        """Mark one error recovered: that same call later worked. Never deleted."""
        with self._session() as s, s.begin():
            s.execute(update(RunError).where(RunError.id == error_id).values(resolved=True))

    # ── sources (evidence) ──────────────────────────────────────────────────
    def add_source(self, run_id: str, source_id: str, kind: str, text: str) -> None:
        """Store a tool-returned text once per (run, source_id)."""
        with self._session() as s, s.begin():
            exists = s.scalars(
                select(RunSource.id).where(
                    RunSource.run_id == run_id, RunSource.source_id == source_id
                )
            ).first()
            if exists is None:
                s.add(RunSource(run_id=run_id, source_id=source_id, kind=kind, text=text))

    def list_sources(self, run_id: str) -> dict[str, str]:
        with self._session() as s:
            rows = s.scalars(select(RunSource).where(RunSource.run_id == run_id))
            return {r.source_id: r.text for r in rows}

    # ── document chunks (vectors) ───────────────────────────────────────────
    @staticmethod
    def _of_side(side: str):
        """Chunks of one side. Rows from before migration 0008 have no side: prospect."""
        if side not in SIDES:
            raise ValueError(f"unknown side {side!r}")
        own = DocChunk.side == side
        return own if side == COMPANY else or_(own, DocChunk.side.is_(None))

    def save_chunks(self, scope: str, side: str, chunks: list[dict]) -> None:
        """Upsert by (scope, chunk_id); the id already differs per side. Each chunk:
        chunk_id, filename, chunk_index, text, embedding (list of floats)."""
        if side not in SIDES:
            raise ValueError(f"unknown side {side!r}")
        with self._session() as s, s.begin():
            for c in chunks:
                row = s.scalars(
                    select(DocChunk).where(
                        DocChunk.scope == scope, DocChunk.chunk_id == c["chunk_id"]
                    )
                ).first()
                if row is None:
                    row = DocChunk(scope=scope, chunk_id=c["chunk_id"])
                    s.add(row)
                row.side = side
                row.filename = c["filename"]
                row.chunk_index = int(c["chunk_index"])
                row.text = c["text"]
                row.embedding_json = json.dumps(c["embedding"])

    def list_chunks(self, scope: str, side: str) -> list[dict]:
        with self._session() as s:
            rows = s.scalars(
                select(DocChunk)
                .where(DocChunk.scope == scope, self._of_side(side))
                .order_by(DocChunk.id)
            )
            return [
                {
                    "chunk_id": r.chunk_id,
                    "filename": r.filename,
                    "chunk_index": r.chunk_index,
                    "text": r.text,
                    "embedding": json.loads(r.embedding_json),
                }
                for r in rows
            ]

    def copy_chunks(self, from_scope: str, to_scope: str, side: str) -> int:
        """Give a new run another run's chunks of one side. Returns how many."""
        with self._session() as s, s.begin():
            rows = s.scalars(
                select(DocChunk)
                .where(DocChunk.scope == from_scope, self._of_side(side))
                .order_by(DocChunk.id)
            ).all()
            for r in rows:
                s.add(
                    DocChunk(
                        scope=to_scope,
                        side=side,
                        chunk_id=r.chunk_id,
                        filename=r.filename,
                        chunk_index=r.chunk_index,
                        text=r.text,
                        embedding_json=r.embedding_json,
                    )
                )
            return len(rows)

    def source_counts(self, run_id: str) -> dict[str, int]:
        """How many sources of each kind a run stored (no text)."""
        with self._session() as s:
            rows = s.execute(
                select(RunSource.kind, func.count())
                .where(RunSource.run_id == run_id)
                .group_by(RunSource.kind)
            ).all()
        return {k: int(n) for k, n in rows}

    def count_chunks(self, scope: str, side: str | None = None) -> int:
        with self._session() as s:
            q = select(func.count()).select_from(DocChunk).where(DocChunk.scope == scope)
            if side is not None:
                q = q.where(self._of_side(side))
            return int(s.scalar(q) or 0)

    def delete_chunks_before(self, before: datetime) -> int:
        """Retention: delete every chunk created before `before`."""
        with self._session() as s, s.begin():
            return s.execute(delete(DocChunk).where(DocChunk.created_at < before)).rowcount or 0

    # ── approval decisions and audit log ────────────────────────────────────
    def record_decision(
        self,
        run_id: str,
        decision: str,
        actor: str,
        reason: str = "",
        score: float | None = None,
        verdict: str | None = None,
        override: dict | None = None,
        audit: tuple[str, dict] | None = None,
    ) -> bool:
        """Store the run's one decision, with the changed outcome and the audit entry (event,
        detail) that belong to it: all of it or nothing. False if the run already has one."""
        try:
            with self._session() as s, s.begin():
                if override:
                    s.add(RunArtifact(run_id=run_id, kind="override", data_json=_dumps(override)))
                if audit:
                    event, detail = audit
                    s.add(AuditEntry(run_id=run_id, event=event, actor=actor,
                                     detail_json=_dumps(detail)))  # fmt: skip
                s.add(
                    Decision(
                        run_id=run_id,
                        decision=decision,
                        actor=actor,
                        reason=reason or "",
                        score=score,
                        verdict=verdict,
                    )
                )
        except IntegrityError:
            return False
        return True

    def get_decision(self, run_id: str) -> dict | None:
        with self._session() as s:
            d = s.scalars(select(Decision).where(Decision.run_id == run_id)).first()
            return self._decision_dict(d)

    @staticmethod
    def _decision_dict(d: Decision | None) -> dict | None:
        if d is None:
            return None
        return {
            "decision": d.decision,
            "actor": d.actor,
            "reason": d.reason,
            "score": d.score,
            "verdict": d.verdict,
            "created_at": _iso(d.created_at),
        }

    def add_audit(
        self, run_id: str, event: str, actor: str = "", detail: dict | None = None
    ) -> None:
        with self._session() as s, s.begin():
            s.add(
                AuditEntry(
                    run_id=run_id, event=event, actor=actor, detail_json=_dumps(detail or {})
                )
            )

    def list_audit(self, run_id: str) -> list[dict]:
        with self._session() as s:
            rows = s.scalars(
                select(AuditEntry).where(AuditEntry.run_id == run_id).order_by(AuditEntry.id)
            )
            return [
                {
                    "event": r.event,
                    "actor": r.actor,
                    "detail": json.loads(r.detail_json or "{}"),
                    "created_at": _iso(r.created_at),
                }
                for r in rows
            ]

    def list_audit_all(self, limit: int = 100, run_ids: set[str] | None = None) -> list[dict]:
        """Audit events across runs, newest first, each with its run's company name; with
        run_ids, only those runs' events."""
        if run_ids is not None and not run_ids:
            return []
        with self._session() as s:
            q = select(AuditEntry, Run.org_name, Run.status).join(Run, Run.id == AuditEntry.run_id)
            if run_ids is not None:
                q = q.where(AuditEntry.run_id.in_(run_ids))
            rows = s.execute(
                q.order_by(AuditEntry.created_at.desc(), AuditEntry.id.desc()).limit(limit)
            ).all()
            return [
                {
                    "run_id": r.run_id,
                    "org_name": org,
                    "event": r.event,
                    "actor": r.actor,
                    "detail": json.loads(r.detail_json or "{}"),
                    "created_at": _iso(r.created_at),
                    "run_status": status,
                }
                for r, org, status in rows
            ]

    def artifacts_for(self, run_ids: list[str], kinds: tuple[str, ...]) -> dict:
        """{run_id: {kind: data}} for many runs in one query (the runs list)."""
        if not run_ids:
            return {}
        with self._session() as s:
            rows = s.execute(
                select(RunArtifact.run_id, RunArtifact.kind, RunArtifact.data_json).where(
                    RunArtifact.run_id.in_(run_ids), RunArtifact.kind.in_(kinds)
                )
            ).all()
        out: dict = {}
        for rid, kind, data in rows:
            out.setdefault(rid, {})[kind] = json.loads(data)
        return out

    def states_for(self, run_ids: list[str]) -> dict[str, dict]:
        """{run_id: state} for many runs in one query."""
        if not run_ids:
            return {}
        with self._session() as s:
            rows = s.execute(select(Run.id, Run.state_json).where(Run.id.in_(run_ids))).all()
        return {rid: json.loads(data or "{}") for rid, data in rows}

    # ── single-use OAuth states ─────────────────────────────────────────────
    @staticmethod
    def _state_hash(state: str) -> str:
        return hashlib.sha256(state.encode("utf-8")).hexdigest()

    def create_oauth_state(self, run_id: str, ttl_seconds: int = 600) -> str:
        """A random state for one login; only its SHA-256 is stored."""
        state = secrets.token_urlsafe(32)
        with self._session() as s, s.begin():
            s.add(
                OAuthState(
                    state_hash=self._state_hash(state),
                    run_id=run_id,
                    expires_at=utcnow() + timedelta(seconds=ttl_seconds),
                )
            )
        return state

    def consume_oauth_state(self, state: str) -> str | None:
        """The run id if the state is known, unused and unexpired; marks it used.
        A second call with the same state returns None."""
        if not state or len(state) > 200:
            return None
        h = self._state_hash(state)
        now = utcnow()
        with self._session() as s, s.begin():
            res = s.execute(
                update(OAuthState)
                .where(
                    OAuthState.state_hash == h,
                    OAuthState.used_at.is_(None),
                    OAuthState.expires_at > now,
                )
                .values(used_at=now)
            )
            if (res.rowcount or 0) != 1:
                return None
            return s.scalars(select(OAuthState.run_id).where(OAuthState.state_hash == h)).first()

    def oauth_state_info(self, state: str) -> dict | None:
        """Without using it: the run a state belongs to and whether it has expired or was
        used, or None if it is unknown. Lets an expired sign-in return to its run."""
        if not state or len(state) > 200:
            return None
        with self._session() as s:
            row = s.scalars(
                select(OAuthState).where(OAuthState.state_hash == self._state_hash(state))
            ).first()
            if row is None:
                return None
            expires = row.expires_at
            if expires.tzinfo is None:  # SQLite returns naive UTC
                expires = expires.replace(tzinfo=timezone.utc)
            return {
                "run_id": row.run_id,
                "expired": expires <= utcnow(),
                "used": row.used_at is not None,
            }

    # ── external API cache and usage ────────────────────────────────────────
    def cache_get(self, key: str) -> Any | None:
        with self._session() as s:
            row = s.get(ApiCache, key)
            return json.loads(row.response_json) if row else None

    def cache_created_at(self, key: str) -> datetime | None:
        with self._session() as s:
            row = s.get(ApiCache, key)
            return row.created_at if row else None

    def cache_put(
        self, key: str, provider: str, request: Any, response: Any, replace: bool = False
    ) -> None:
        """Store a response once; with replace, an existing entry gets the new response
        and a new creation time (a refreshed search, owner 2026-12-26)."""
        with self._session() as s, s.begin():
            row = s.get(ApiCache, key)
            if row is not None and replace:
                row.response_json = _dumps(response)
                row.created_at = utcnow()
            elif row is None:
                s.add(
                    ApiCache(
                        key=key,
                        provider=provider,
                        request_json=_dumps(request),
                        response_json=_dumps(response),
                    )
                )

    def record_usage(
        self,
        run_id: str | None,
        provider: str,
        node: str,
        kind: str,
        units: int,
        cached: bool,
        *,
        model: str | None = None,
        started_at: datetime | None = None,
        duration_ms: int | None = None,
        attempt: int | None = None,
        status: str | None = None,
        http_status: int | None = None,
        wait_seconds: float | None = None,
        error_id: int | None = None,
        detail: dict | None = None,
    ) -> None:
        """One try of an external call (status ok or failed) or a cache hit (cached).
        `detail` is stored as JSON: never a prompt, a reply, a key or page text."""
        with self._session() as s, s.begin():
            s.add(
                ApiUsage(
                    run_id=run_id,
                    provider=provider,
                    node=node,
                    kind=kind,
                    units=units,
                    cached=cached,
                    model=model,
                    started_at=started_at,
                    duration_ms=duration_ms,
                    attempt=attempt,
                    status=status,
                    http_status=http_status,
                    wait_seconds=wait_seconds,
                    error_id=error_id,
                    detail_json=None if detail is None else _dumps(detail),
                )
            )

    def daily_limit_hit(self, providers: tuple[str, ...], since: datetime) -> bool:
        """Whether one of these providers refused a call for its daily limit since then."""
        with self._session() as s:
            details = s.scalars(
                select(ApiUsage.detail_json).where(
                    ApiUsage.provider.in_(providers),
                    ApiUsage.http_status == 429,
                    ApiUsage.created_at >= since,
                )
            ).all()
        return any(json.loads(d or "{}").get("limit") == "daily" for d in details)

    def usage_summary(self, run_id: str) -> dict:
        """{provider: {"units": billed units, "calls": uncached calls,
        "cache_hits": n, "by_node": {node: units}}}"""
        out: dict = {}
        with self._session() as s:
            rows = s.scalars(select(ApiUsage).where(ApiUsage.run_id == run_id)).all()
        for r in rows:
            p = out.setdefault(r.provider, {"units": 0, "calls": 0, "cache_hits": 0, "by_node": {}})
            if r.cached:
                p["cache_hits"] += 1
            else:
                p["calls"] += 1
                p["units"] += r.units
                p["by_node"][r.node] = p["by_node"].get(r.node, 0) + r.units
        return out

    def usage_units_since(self, provider: str, since: datetime) -> int:
        with self._session() as s:
            total = s.scalar(
                select(func.coalesce(func.sum(ApiUsage.units), 0)).where(
                    ApiUsage.provider == provider,
                    ApiUsage.cached.is_(False),
                    ApiUsage.created_at >= since,
                )
            )
            return int(total or 0)

    # ── uploads ─────────────────────────────────────────────────────────────
    @staticmethod
    def _upload_dict(r: Upload) -> dict:
        return {
            "upload_id": r.id,
            "run_id": r.run_id,
            "side": r.side or PROSPECT,
            "original_name": r.original_name,
            "stored_name": r.stored_name,
            "path": r.path,
            "size_bytes": r.size_bytes,
            "content_sha256": r.content_sha256,
            "pages": r.pages,
            "deleted_at": _iso(r.deleted_at),
        }

    def create_upload(
        self,
        original_name: str,
        stored_name: str,
        path: str,
        size_bytes: int,
        sha256: str,
        side: str,
        pages: int | None = None,
    ) -> str:
        if side not in SIDES:
            raise ValueError(f"unknown side {side!r}")
        upload_id = uuid.uuid4().hex
        with self._session() as s, s.begin():
            s.add(
                Upload(
                    id=upload_id,
                    original_name=original_name,
                    stored_name=stored_name,
                    path=path,
                    size_bytes=size_bytes,
                    content_sha256=sha256,
                    side=side,
                    pages=pages,
                )
            )
        return upload_id

    def uploads_by_id(self, upload_ids: list[str]) -> list[dict]:
        """These uploads, in the order given (unknown ids skipped)."""
        if not upload_ids:
            return []
        with self._session() as s:
            rows = s.scalars(select(Upload).where(Upload.id.in_(upload_ids)))
            found = {r.id: self._upload_dict(r) for r in rows}
        return [found[i] for i in upload_ids if i in found]

    def run_uploads(self, run_id: str) -> list[dict]:
        """The files that belong to a run, oldest first."""
        with self._session() as s:
            rows = s.scalars(
                select(Upload).where(Upload.run_id == run_id).order_by(Upload.created_at, Upload.id)
            )
            return [self._upload_dict(r) for r in rows]

    def claim_uploads(self, run_id: str, upload_ids: list[str] | None = None) -> list[dict]:
        """Attach the named, still unclaimed uploads to a run. Without ids nothing is
        claimed: a run never picks up a file another visitor uploaded."""
        if not upload_ids:
            return []
        with self._session() as s, s.begin():
            q = select(Upload).where(Upload.run_id.is_(None), Upload.id.in_(upload_ids))
            rows = s.scalars(q.order_by(Upload.created_at)).all()
            now = utcnow()
            for r in rows:
                r.run_id = run_id
                r.claimed_at = now
            return [self._upload_dict(r) for r in rows]

    def copy_uploads(self, from_run: str, to_run: str) -> list[dict]:
        """The same file records for a new run that starts again from an older one."""
        now = utcnow()
        for u in self.run_uploads(from_run):
            with self._session() as s, s.begin():
                s.add(
                    Upload(
                        id=uuid.uuid4().hex,
                        run_id=to_run,
                        original_name=u["original_name"],
                        stored_name=u["stored_name"],
                        path=u["path"],
                        size_bytes=u["size_bytes"],
                        content_sha256=u["content_sha256"],
                        side=u["side"],
                        pages=u["pages"],
                        claimed_at=now,
                    )
                )
        return self.run_uploads(to_run)

    def set_upload_path(self, upload_id: str, path: str) -> None:
        with self._session() as s, s.begin():
            s.execute(update(Upload).where(Upload.id == upload_id).values(path=path))

    def expire_uploads(self, before: datetime) -> int:
        """Retention: mark uploads claimed (or staged and never claimed) before `before`
        as deleted. The record stays; the file and its chunks go."""
        with self._session() as s, s.begin():
            res = s.execute(
                update(Upload)
                .where(
                    Upload.deleted_at.is_(None),
                    func.coalesce(Upload.claimed_at, Upload.created_at) < before,
                )
                .values(deleted_at=utcnow())
            )
            return res.rowcount or 0


class RunReads:
    """One run's saved data, for one answer: a single database connection, and every table
    asked at most once (all artifacts together). Only reads. Anything about another run goes
    to the database as usual. Artifacts are parsed again for each caller, so nobody sees
    another caller's changes."""

    _ONCE = frozenset({"list_steps", "list_errors", "list_audit", "usage_summary"})
    _READS = _ONCE | {"artifacts_for", "get_artifact", "list_run_heads", "public_run_ids"}

    def __init__(self, repo: SqlRunRepository, run_id: str):
        self._repo, self._run_id, self._kept = repo, run_id, {}

    def _keep(self, name: str, read):
        if name not in self._kept:
            self._kept[name] = read()
        return self._kept[name]

    def _row(self, run_id: str) -> tuple:
        if run_id != self._run_id:
            return self._repo.run_row(run_id)
        return self._keep("row", lambda: self._repo.run_row(run_id))

    def get_run(self, run_id: str) -> dict | None:
        return self._row(run_id)[0]

    def get_state(self, run_id: str) -> dict:
        return json.loads(self._row(run_id)[1])

    def get_decision(self, run_id: str) -> dict | None:
        return self._row(run_id)[2]

    def _texts(self) -> dict[str, str]:
        return self._keep("artifacts", lambda: self._repo.artifact_texts(self._run_id))

    def get_artifact(self, run_id: str, kind: str) -> Any | None:
        if run_id != self._run_id:
            return self._repo.get_artifact(run_id, kind)
        text = self._texts().get(kind)
        return None if text is None else json.loads(text)

    def artifacts_for(self, run_ids: list[str], kinds: tuple[str, ...]) -> dict:
        if list(run_ids) != [self._run_id]:
            return self._repo.artifacts_for(run_ids, kinds)
        return {self._run_id: {k: json.loads(t) for k, t in self._texts().items() if k in kinds}}

    def is_public_sample(self, run_id: str) -> bool:
        return (self.get_artifact(run_id, VISIBILITY) or {}).get("public_sample") is True

    def _sources(self) -> list[tuple[str, str, str]]:
        return self._keep("sources", lambda: self._repo.source_rows(self._run_id))

    def list_sources(self, run_id: str) -> dict[str, str]:
        if run_id != self._run_id:
            return self._repo.list_sources(run_id)
        return {source_id: text for source_id, _, text in self._sources()}

    def source_counts(self, run_id: str) -> dict[str, int]:
        if run_id != self._run_id:
            return self._repo.source_counts(run_id)
        return dict(Counter(kind for _, kind, _ in self._sources()))

    def __getattr__(self, name: str):
        if name not in self._READS:
            raise AttributeError(f"{name} is not a read of one run")
        read = getattr(self._repo, name)
        if name not in self._ONCE:
            return read
        return lambda run_id: (
            self._keep(name, lambda: read(run_id)) if run_id == self._run_id else read(run_id)
        )


class LiveRun:
    """The repository as one running analysis writes to it. Once the run has ended (it
    failed, was stopped, or another process took over after a restart), a late step or
    result changes nothing. Reads, usage counts and error rows always go through."""

    _WRITES = frozenset(
        {
            "add_step",
            "add_source",
            "add_tool_log",
            "add_audit",
            "save_artifact",
            "save_chunks",
            "set_state",
            "update_run",
        }
    )

    def __init__(self, repo: SqlRunRepository, run_id: str):
        self._repo, self._run_id = repo, run_id

    def live(self, run_id: str) -> LiveRun:
        return self if run_id == self._run_id else self._repo.live(run_id)

    def __getattr__(self, name: str):
        attr = getattr(self._repo, name)
        if name not in self._WRITES:
            return attr

        def write(*args, **kw):
            if self._repo.is_active(self._run_id):
                return attr(*args, **kw)
            logger.warning("run %s has ended: a late %s was ignored", self._run_id, name)
            return None

        return write


# ── wiring ──────────────────────────────────────────────────────────────────
_lock = threading.Lock()
_repos: dict[str, SqlRunRepository] = {}


def init_db(url: str | None = None) -> None:
    """Apply Alembic migrations up to head."""
    import os

    from alembic import command
    from alembic.config import Config

    from edge.db import BASE_DIR, database_url

    cfg = Config(os.path.join(BASE_DIR, "alembic.ini"))
    cfg.set_main_option("script_location", os.path.join(BASE_DIR, "migrations"))
    cfg.set_main_option("sqlalchemy.url", url or database_url())
    command.upgrade(cfg, "head")


def get_repository(url: str | None = None) -> SqlRunRepository:
    """One repository (connection pool) per database URL in this process."""
    from edge.db import database_url

    url = url or database_url()
    with _lock:
        if url not in _repos:
            _repos[url] = SqlRunRepository(make_engine(url))
        return _repos[url]
