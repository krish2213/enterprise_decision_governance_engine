"""EDGE v2 — Flask API.

All run state lives in the repository keyed by run_id (no module-level pipeline
state). The legacy endpoints used by the current frontend keep their response
shapes; see docs/api-changes.md for what changed.
"""

import json
import logging
import os
import re
import sys
import threading
import time
import uuid
from io import BytesIO

from dotenv import load_dotenv
from flask import Flask, Response, g, jsonify, request, send_file
from flask_cors import CORS

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import edge  # noqa: E402
from config import models_in_use  # noqa: E402
from edge import files as edge_files  # noqa: E402
from edge import stop  # noqa: E402
from edge.access import is_owner, proxy_info, require_access  # noqa: E402
from edge.crm import crm_status  # noqa: E402
from edge.db import db_calls  # noqa: E402
from edge.endings import (  # noqa: E402
    end_failed,
    end_interrupted,
    failure_view,
    view_of,
    without_outcome_events,
    without_result,
)
from edge.errors import safe_message  # noqa: E402
from edge.logging_setup import configure_logging, request_id_var  # noqa: E402
from edge.repository import (  # noqa: E402
    ACTIVE_STATUSES,
    COMPANY,
    PROSPECT,
    SIDES,
    get_repository,
    init_db,
)
from edge.run_view import with_sources  # noqa: E402

RESULT_STATUSES = ("awaiting_approval", "approved", "completed", "rejected")
from error_handler import log_error  # noqa: E402

logger = logging.getLogger("edge")

app = Flask(__name__)


def _cors_origins() -> list[str]:
    raw = os.getenv("EDGE_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return [o.strip() for o in raw.split(",") if o.strip()]


# Allowlist only (v1 allowed every origin). The Vite dev proxy is same-origin anyway.
CORS(app, resources={r"/api/*": {"origins": _cors_origins()}})
# Requests larger than this are rejected by Flask with 413 before reaching a handler.
app.config["MAX_CONTENT_LENGTH"] = edge_files.max_upload_bytes() + 64 * 1024


_REQUEST_ID = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")
request_logger = logging.getLogger("edge.request")


@app.before_request
def _start_request():
    rid = request.headers.get("X-Request-ID", "")
    g.request_id = rid if _REQUEST_ID.match(rid) else uuid.uuid4().hex
    g.request_token = request_id_var.set(g.request_id)
    g.started = time.perf_counter()
    g.db_calls = [0]
    g.db_token = db_calls.set(g.db_calls)


@app.after_request
def _finish_request(resp):
    rid = getattr(g, "request_id", None)
    if rid:
        resp.headers["X-Request-ID"] = rid
        request_logger.info(
            "%s %s -> %s",
            request.method,
            request.path,
            resp.status_code,
            extra={
                "event": "request",
                "method": request.method,
                "path": request.path,
                "status": resp.status_code,
                "duration_ms": round((time.perf_counter() - g.started) * 1000, 1),
            },
        )
        _log_slow_request()
    return resp


SLOW_REQUEST_S = 2


def _log_slow_request() -> None:
    """The address pattern, the time and the number of database calls; nothing else."""
    took = time.perf_counter() - g.started
    if took <= SLOW_REQUEST_S:
        return
    request_logger.warning(
        "slow request",
        extra={
            "event": "slow_request",
            "route": request.url_rule.rule if request.url_rule else "unknown",
            "duration_ms": round(took * 1000),
            "db_calls": g.db_calls[0],
        },
    )


@app.teardown_request
def _reset_request_id(_exc):
    token = getattr(g, "request_token", None)
    if token is not None:
        request_id_var.reset(token)
        db_calls.reset(g.db_token)


@app.after_request
def _security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
    return resp


@app.errorhandler(413)
def _too_large(_e):
    mb = edge_files.max_upload_bytes() // (1024 * 1024)
    return jsonify({"success": False, "error": f"Upload too large (max {mb} MB)."}), 413


SERVER_ERROR = "Something went wrong on our side. Please try again."
REPORT_ERROR = "The report couldn\u2019t be prepared. The result and your decision are saved."


@app.errorhandler(Exception)
def _unexpected(e):
    """An error nobody planned for: a plain message, and the row in the error log. Only
    a signed-in user gets the row's id, and only when the row was really saved, with the
    run in the address when there is such a run."""
    from werkzeug.exceptions import HTTPException

    if isinstance(e, HTTPException):
        return e
    run_id = (request.view_args or {}).get("run_id")
    try:
        known = bool(run_id) and _repo().get_run(run_id) is not None
    except Exception:  # the database is the problem: the first error is the one to record
        logger.exception("could not look up the run of a failed request")
        known = False
    context = {"path": request.path} | ({"run_id": run_id} if known else {})
    error_id = log_error("request", "api", e, context, repo=_repo())["error_id"]
    body = {"success": False, "error": SERVER_ERROR}
    if error_id is not None and _owner():
        body |= {"error_id": error_id} | ({"run_id": run_id} if known else {})
    return jsonify(body), 500


# Serialises the "is a run active? → create run" check (live concurrency cap: 1).
_start_lock = threading.Lock()


def _repo():
    return app.config.get("EDGE_REPO") or get_repository()


def _daily_run_cap() -> int:
    try:
        return max(0, int(os.getenv("EDGE_DAILY_RUN_CAP", "5")))
    except ValueError:
        return 5


def _now():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc)


def _retention_days() -> float:
    return float(os.getenv("EDGE_RETENTION_DAYS", "7"))


# ── uploads ─────────────────────────────────────────────────────────────────
@app.route("/api/upload", methods=["POST"])
@require_access
def upload():
    """Stage one document (multipart: "file", and "side", whose file it is: company or
    prospect). It is attached only to the analysis whose /api/run request lists its
    upload_id, and read only for that analysis."""
    if not edge_files.uploads_enabled():
        return jsonify({"success": False, "error": "Uploads are disabled on this deployment."}), 403
    side = request.form.get("side", "")
    if side not in SIDES:
        return jsonify({"success": False, "error": "side must be company or prospect."}), 400
    if "file" not in request.files:
        return jsonify({"success": False, "error": "No file provided."}), 400
    file = request.files["file"]
    try:
        safe_name = edge_files.sanitize_filename(file.filename)
        data = file.read()
        read = edge_files.validate_upload(data, safe_name)
    except ValueError as e:
        return jsonify({"success": False, "error": f"Invalid file: {e}"}), 400
    stored_name, path = edge_files.stage_upload(data, safe_name)
    upload_id = _repo().create_upload(
        file.filename or safe_name,
        stored_name,
        path,
        len(data),
        edge_files.sha256_bytes(data),
        side,
        read["pages"],
    )
    return jsonify(
        {
            "success": True,
            "filename": stored_name,
            "upload_id": upload_id,
            "side": side,
            "read": read,
            "message": f'"{stored_name}" uploaded. It will be used by the analysis you start next.',
        }
    )


@app.route("/api/settings", methods=["GET"])
@require_access
def settings():
    """What the New analysis page tells a person about their documents: the size limit, the
    days files are kept and the AI models in use, by name."""
    return jsonify(
        {
            "upload_mb": _whole(edge_files.max_upload_mb()),
            "retention_days": _whole(_retention_days()),
            "models": models_in_use(),
        }
    )


def _whole(n: float) -> float | int:
    return int(n) if float(n).is_integer() else n


# ── runs ────────────────────────────────────────────────────────────────────
def _index_files(repo, run_id: str, uploads: list[dict], keep: bool) -> None:
    """Read each side's files into the run. A side whose chunks were already copied from
    an earlier run is left alone. `keep`: the files still belong to that earlier run."""
    from edge.embeddings import use_run
    from rag.doc_loader import embed_and_store_documents

    for side in SIDES:
        mine = [u for u in uploads if u["side"] == side]
        if not mine or repo.count_chunks(run_id, side):
            continue
        stop.check(repo, run_id)
        paths = edge_files.move_uploads_to_run(run_id, mine, side, keep=keep)
        for upload_id, path in paths.items():
            repo.set_upload_path(upload_id, path)
        with use_run(run_id):  # embedding requests are counted against this run
            folder = edge_files.run_docs_dir(run_id, side)
            embed_and_store_documents(folder, run_id, side, repo=repo.live(run_id))


def _run_pipeline(
    run_id: str, org_name: str, principal_company_name: str, uploads: list, keep: bool = False
):
    from edge import resources

    repo = _repo()
    sampler = None
    try:
        repo.start_run(run_id)
        _index_files(repo, run_id, uploads, keep)
        # Analysis (all the agents) runs inside the workflow and stops at approval.
        with resources.AnonSampler() as sampler:
            _workflow().start(run_id, org_name, principal_company_name)
    except stop.RunStopped:
        repo.end_run(run_id, "stopped")
    except Exception as e:
        end_failed(repo, run_id, e, "pipeline")
    finally:
        stop.clear(run_id)
        _record_memory(repo, run_id, sampler)


def _record_memory(repo, run_id: str, sampler=None) -> None:
    """Save the memory figures after the analysis (measurement only: never fails a run)."""
    from edge import resources

    try:
        snapshot = resources.memory_snapshot(
            sampler=sampler, tool_server=repo.get_artifact(run_id, "tool_server_memory")
        )
        repo.save_artifact(run_id, "resources", snapshot)
        logger.info("run %s memory: %s", run_id, snapshot)
    except Exception as e:
        logger.warning("run %s: memory snapshot not saved (%s)", run_id, type(e).__name__)


def _workflow():
    from edge.graph import get_workflow

    return get_workflow(_repo())


def _start_thread(*args):
    threading.Thread(target=_run_pipeline, args=args, daemon=True).start()


@app.route("/api/run", methods=["POST"])
@require_access
def run_pipeline():
    data = request.get_json(silent=True) or {}
    org_name = str(data.get("org_name", "")).strip()
    principal_company_name = str(data.get("principal_company_name", "")).strip()
    upload_ids = data.get("upload_ids") or []
    again_from = data.get("again_from") or None
    actor = data.get("actor") or ""
    if not isinstance(actor, str) or len(actor.strip()) > 100:
        return jsonify(
            {"success": False, "error": "actor must be text of at most 100 characters."}
        ), 400
    if again_from is not None:
        old = _repo().get_run(again_from) if isinstance(again_from, str) else None
        if not old:
            return _run_not_found()
        org_name, principal_company_name = old["org_name"], old["principal_name"] or ""
    if not org_name:
        return jsonify({"success": False, "error": "org_name is required."}), 400
    if len(org_name) > 200 or len(principal_company_name) > 200:
        return jsonify({"success": False, "error": "Names must be at most 200 characters."}), 400
    if any(ord(ch) < 32 for ch in org_name + principal_company_name):
        return jsonify(
            {"success": False, "error": "Names must not contain control characters."}
        ), 400
    if not (isinstance(upload_ids, list) and all(isinstance(u, str) for u in upload_ids)):
        return jsonify({"success": False, "error": "upload_ids must be a list of strings."}), 400
    if again_from is None and not upload_ids:
        return jsonify({"success": False, "error": NO_COMPANY_FILE}), 400
    repo = _repo()
    with _start_lock:
        active = repo.active_run()
        if active:
            return jsonify(
                {
                    "success": False,
                    "error": f"Pipeline already running for '{active['org_name']}'.",
                    "run_id": active["run_id"],
                }
            ), 409
        edge_files.clean_up(repo, _retention_days())
        from edge.llm_budget import LlmBudget, quota_day_start

        cap = _daily_run_cap()
        if repo.count_runs_since(quota_day_start(_now())) >= cap:
            return jsonify(
                {
                    "success": False,
                    "error": f"Daily run cap reached ({cap} runs per day). Try again tomorrow.",
                }
            ), 429
        budget = LlmBudget(repo, None)
        refusal = budget.start_refusal()
        if refusal:
            status = 503 if budget.limit_too_low() else 429
            return jsonify({"success": False, "error": refusal}), status
        if again_from:
            uploads = repo.run_uploads(again_from)
            missing = _gone_again(repo, again_from, uploads)
        else:
            upload_ids = list(dict.fromkeys(upload_ids))
            uploads = repo.uploads_by_id(upload_ids)
            missing = _gone(uploads, len(upload_ids))
        if missing is not None:
            return jsonify(
                {
                    "success": False,
                    "code": "files_gone",
                    "error": FILES_GONE,
                    "org_name": org_name,
                    "principal_company_name": principal_company_name,
                    "missing": missing,
                }
            ), 409
        if not any(u["side"] == COMPANY for u in uploads):
            return jsonify({"success": False, "error": NO_COMPANY_FILE}), 400
        run_id = repo.create_run(org_name, principal_company_name)
        try:
            if again_from:
                uploads = repo.copy_uploads(again_from, run_id)
                for side in SIDES:
                    repo.copy_chunks(again_from, run_id, side)
            else:
                uploads = repo.claim_uploads(run_id, upload_ids)
            _audit_run_started(
                repo, run_id, actor.strip(), org_name, principal_company_name, uploads
            )
            _start_thread(run_id, org_name, principal_company_name, uploads, bool(again_from))
        except Exception as e:  # never leave a run active that nothing is working on
            end_failed(repo, run_id, e, "start")
            raise
    return jsonify(
        {
            "success": True,
            "org_name": org_name,
            "run_id": run_id,
            "company_documents": sum(u["side"] == COMPANY for u in uploads),
            "client_documents": sum(u["side"] == PROSPECT for u in uploads),
        }
    )


NO_COMPANY_FILE = "Add at least one file about your company."
FILES_GONE = "The files for this analysis are no longer on the server. Add them again."


def _gone(uploads: list[dict], asked: int) -> list[str] | None:
    """The names of staged files that can no longer be used (already used by another
    analysis, expired, or lost when the server restarted), or None when all are there.
    An id the server does not know has no name to give."""
    bad = [
        u["original_name"]
        for u in uploads
        if u["run_id"] or u["deleted_at"] or not os.path.exists(u["path"])
    ]
    return bad if bad or len(uploads) < asked else None


def _gone_again(repo, run_id: str, uploads: list[dict]) -> list[str] | None:
    """The same for starting again: a side is there when its chunks are, or (the run
    ended before it was read) when its files still are."""
    bad = [
        u["original_name"]
        for u in uploads
        if u["deleted_at"]
        or not (repo.count_chunks(run_id, u["side"]) or os.path.exists(u["path"]))
    ]
    has_company = any(u["side"] == COMPANY for u in uploads)
    return bad if bad or not has_company else None


@app.route("/api/runs/<run_id>/stop", methods=["POST"])
@require_access
def stop_run(run_id):
    """Ask a running analysis to stop. Body {"actor"}. It ends after its current step;
    any wait ends at once. Asking again gives the same answer."""
    data = request.get_json(silent=True)
    actor = data.get("actor") if isinstance(data, dict) else None
    if not isinstance(actor, str) or not 0 < len(actor.strip()) <= 100:
        return jsonify({"success": False, "error": "Say who stops it (1 to 100 characters)."}), 400
    repo = _repo()
    if not repo.get_run(run_id):
        return _run_not_found()
    at = repo.request_stop(run_id, actor.strip())
    if at is None:
        return jsonify({"success": False, "error": "This analysis has already finished."}), 409
    if repo.is_active(run_id):
        stop.signal(run_id)
    return jsonify({"success": True, "run_id": run_id, "stop_requested_at": at.isoformat()})


def _audit_run_started(repo, run_id, actor, org_name, principal_name, uploads) -> None:
    """Who started the run and with which documents: names only, never their text."""
    repo.add_audit(
        run_id,
        "run_started",
        actor,
        {
            "org_name": org_name,
            "principal_name": principal_name,
            "client_documents": [u["original_name"] for u in uploads if u["side"] == PROSPECT],
            "seller_documents": [u["original_name"] for u in uploads if u["side"] == COMPANY],
        },
    )


_EMPTY_STATUS = {
    "run_id": None,
    "status": None,
    "review_status": None,
    "running": False,
    "stopping": False,
    "failure": None,
    "stopped_by": None,
    "current_stage": None,
    "started_at": None,
    "current_agent": None,
    "timeline": [],
    "steps": [],
    "is_complete": False,
    "is_failed": False,
    "awaiting_approval": False,
    "awaiting_crm_login": False,
    "decision": None,
    "audit": [],
    "pipeline_output": None,
    "errors": [],
    "recovered_errors": [],
    "has_recovery": False,
    "error_message": None,
    "usage": {},
}


def _safe_error_rows(rows: list[dict]) -> list[dict]:
    """Errors in a run view, for everyone: no context and a safe message."""
    return [
        {k: v for k, v in e.items() if k != "context"}
        | {"error_message": safe_message(e.get("error_message"))}
        for e in rows
    ]


def _ending(run: dict) -> dict:
    """Whether the run is stopping, and why it failed."""
    return {
        "stopping": run["status"] in ACTIVE_STATUSES and bool(run["stop_requested_at"]),
        "failure": failure_view(run, _owner()),
    }


def _status_payload(run: dict, repo=None) -> dict:
    repo = repo or view_of(_repo(), run)
    run_id = run["run_id"]
    state = repo.get_state(run_id)
    pipeline = repo.get_artifact(run_id, "pipeline")
    errors = repo.list_errors(run_id)
    # A result is viewable once analysis has finished, whatever the decision.
    is_complete = run["status"] in RESULT_STATUSES and bool(pipeline)
    is_failed = run["status"] == "failed"
    stage = (
        "complete"
        if is_complete
        else run["status"]
        if run["status"] in ("failed", "stopped")
        else "initializing"
    )
    message = run["error_message"]
    if message and not run["fail_reason"]:  # text stored before reason keys existed
        message = safe_message(message)
    recovered = [e for e in errors if e["resolved"]]
    return {
        "run_id": run_id,
        "status": run["status"],
        "review_status": run["review_status"],
        "running": run["status"] in ACTIVE_STATUSES,
        **_ending(run),
        "stopped_by": run["stopped_by"],
        "current_stage": stage,
        "started_at": run["created_at"],
        "current_agent": state.get("current_agent"),
        "timeline": state.get("timeline", []),
        "steps": repo.list_steps(run_id),
        "is_complete": is_complete,
        "is_failed": is_failed,
        "awaiting_approval": run["status"] == "awaiting_approval",
        "awaiting_crm_login": run["status"] == "approved",
        "decision": repo.get_decision(run_id),
        "audit": with_sources(repo.list_audit(run_id)),
        "pipeline_output": pipeline if is_complete else None,
        "errors": _safe_error_rows([e for e in errors if not e["resolved"]][-10:]),
        "recovered_errors": _safe_error_rows(recovered),
        "has_recovery": bool(recovered) and is_complete,
        "error_message": message or None,
        "usage": repo.usage_summary(run_id),
    }


RUN_NOT_FOUND = "Run not found."


def _owner() -> bool:
    """True if the request carries the right access code (a wrong one counts towards the
    limit). Without it, a request is a visitor's."""
    if "edge_owner" not in g:
        g.edge_owner = is_owner(request)
    return g.edge_owner


def _visible(run: dict | None) -> bool:
    """Whether this request may see the run: always with the code; without it, only a
    run the owner marked as a public sample (owner, 2026-12-26)."""
    return bool(run) and (_owner() or _repo().is_public_sample(run["run_id"]))


def _run_not_found():
    # The same answer for a private run as for a missing one: nothing is revealed.
    return jsonify({"error": RUN_NOT_FOUND}), 404


def _viewer_payload(payload: dict) -> dict:
    from edge.public_view import redact_status

    owner = _owner()
    out = payload if owner else redact_status(payload)
    out["read_only"] = not owner
    return out


@app.route("/api/status/<path:org_name>", methods=["GET"])
def get_status(org_name):
    """Legacy: status of the latest run for this org; for visitors, the latest public
    sample, and the unknown-org answer when there is none."""
    repo = _repo()
    run = repo.latest_run_for_org(org_name, None if _owner() else repo.public_run_ids())
    return jsonify(_viewer_payload(_status_payload(run) if run else dict(_EMPTY_STATUS)))


def _run_rows(repo, runs: list[dict], public: set[str]) -> list[dict]:
    """The runs-list row for each run, in the order given (fields unchanged)."""
    from edge import decision_words
    from edge.needs import evidence_summary
    from edge.public_view import cross_check_counts, evidence_strength, run_summary
    from edge.run_view import outcome_row, research_row

    ids = [r["run_id"] for r in runs]
    arts = repo.artifacts_for(
        ids,
        (
            "pipeline",
            "need_matrix",
            "cross_check",
            "research",
            "outcome",
            "zoho",
            "result_lines",
            "override",
        ),  # fmt: skip
    )
    states = repo.states_for(ids)
    rows = []
    for run in runs:
        rid = run["run_id"]
        a = arts.get(rid, {})
        if run["status"] == "stopped":
            a = without_result(a)
        decision = repo.get_decision(rid)
        row = run_summary(run, a.get("pipeline"), decision, rid in public)
        row["words"] = decision_words.load(repo, run, decision, a)
        matrix, cc = a.get("need_matrix"), a.get("cross_check")
        claims = evidence_summary(matrix) if matrix else None
        row |= (
            {
                "run_seconds": _run_seconds(run, states.get(rid) or {}),
                "claims_verified": claims["verified"] if claims else None,
                "claims_total": claims["total"] if claims else None,
                "cross_check": cross_check_counts(cc),
                "evidence_strength": evidence_strength(cc, matrix),
            }
            | research_row(a.get("research"))
            | outcome_row(a.get("outcome"), matrix, cc, a.get("result_lines"))
        )
        rows.append(row)
    return rows


def _visible_heads(repo) -> tuple[list[dict], set[str]]:
    """Every run the viewer may see (visitors: public samples only), newest first."""
    public = repo.public_run_ids()
    return repo.list_run_heads(None if _owner() else public), public


@app.route("/api/runs", methods=["GET"])
def list_runs():
    """Runs, paged by prospect (one per prospect name and selling company): each one's
    latest finished run, and a newer one that is running or failed. Stopped runs are left
    out. ?q= searches prospects and selling companies. ?filter=
    waiting|decided|all|default (default all; "default" is waiting when any prospect
    is waiting, else all; the answer's `filter` says which). ?offset= and ?limit=
    count prospects (default 10). ?by=run lists single runs instead, newest first
    (?q=, ?offset=, ?limit=, default 20). All with the code; for visitors, public
    samples only, with public totals."""
    from edge import run_list

    repo = _repo()
    heads, public = _visible_heads(repo)
    q = str(request.args.get("q", ""))[:200]
    if request.args.get("by") == "run":
        offset, limit = run_list.page_args(request.args, run_list.RUN_PAGE)
        found = [h for h in heads if run_list.matches(q, h["org_name"])]
        pg = run_list.page_runs(found, offset, limit)
        runs = repo.runs_by_ids([h["run_id"] for h in pg["page"]])
        return jsonify(
            {
                "runs": _run_rows(repo, runs, public),
                "total": pg["total"],
                "total_runs": len(heads),
                "offset": offset,
                "limit": limit,
                "next_offset": pg["next_offset"],
                "q": q,
                "read_only": not _owner(),
            }
        )
    filt = request.args.get("filter", "all")
    if filt not in run_list.FILTERS:
        return jsonify(
            {"success": False, "error": "filter must be waiting, decided, all or default."}
        ), 400
    offset, limit = run_list.page_args(request.args, run_list.PROSPECT_PAGE)
    pg = run_list.page_prospects(heads, q, filt, offset, limit)
    shown = [(p, True) for p in pg["pinned"]] + [(p, False) for p in pg["page"]]
    prospects, ids = [], []
    for p, pinned in shown:
        latest, newer = ((p[k] or {}).get("run_id") for k in ("latest", "newer"))
        shown_ids = [i for i in (latest, newer) if i]
        ids += shown_ids
        prospects.append(
            {
                "name": p["name"],
                "for": p["seller"],
                "key": p["key"],
                "run_count": p["run_count"],
                "latest_run_id": latest,
                "newer_run_id": newer,
                "run_ids": shown_ids,
                "pinned": pinned,
            }
        )
    return jsonify(
        {
            "runs": _run_rows(repo, repo.runs_by_ids(ids), public),
            "prospects": prospects,
            "counts": pg["counts"],
            "overall": pg["overall"],
            "total": pg["total"],
            "total_runs": len(heads),
            "offset": offset,
            "limit": limit,
            "next_offset": pg["next_offset"],
            "filter": pg["filter"],
            "q": q,
            "read_only": not _owner(),
        }
    )


@app.route("/api/prospect-runs", methods=["GET"])
def prospect_runs():
    """One prospect's runs for one selling company, paged (?name=, ?for=, ?offset=,
    ?limit=, default 20; ?order=newest|oldest, default newest). Without ?for=, the runs
    that have no selling company saved. Stopped runs are left out. Visitors see its public samples only; a prospect with none answers like a missing
    one (404)."""
    from edge import run_list

    repo = _repo()
    heads, public = _visible_heads(repo)
    order = request.args.get("order", "newest")
    if order not in ("newest", "oldest"):
        return jsonify({"success": False, "error": "order must be newest or oldest."}), 400
    key = run_list.prospect_key(request.args.get("name"), request.args.get("for"))
    mine = [
        h
        for h in run_list.listed(heads)
        if run_list.prospect_key(h["org_name"], h["principal_name"]) == key
    ]
    if not mine:
        return jsonify({"success": False, "error": "No runs for this company."}), 404
    offset, limit = run_list.page_args(request.args, run_list.RUN_PAGE)
    latest = run_list.latest_finished(mine)
    shown = latest or mine[0]
    pg = run_list.page_runs(mine if order == "newest" else mine[::-1], offset, limit)
    runs = repo.runs_by_ids([h["run_id"] for h in pg["page"]])
    return jsonify(
        {
            "name": shown["org_name"],
            "for": shown["principal_name"] or None,
            "key": key,
            "order": order,
            "total": pg["total"],
            "latest_run_id": latest["run_id"] if latest else None,
            "runs": _run_rows(repo, runs, public),
            "offset": offset,
            "limit": limit,
            "next_offset": pg["next_offset"],
            "read_only": not _owner(),
        }
    )


def _run_seconds(run: dict, state: dict) -> float | None:
    """How long the analysis ran: first to last timeline entry; None while running."""
    from datetime import datetime

    timeline = state.get("timeline") or []
    if run["status"] in ACTIVE_STATUSES or len(timeline) < 2:
        return None
    try:
        a = datetime.fromisoformat(timeline[0]["timestamp"])
        b = datetime.fromisoformat(timeline[-1]["timestamp"])
    except (KeyError, TypeError, ValueError):
        return None
    return round((b - a).total_seconds(), 1)


@app.route("/api/runs/<run_id>", methods=["GET"])
def get_run(run_id):
    """One run: status, timeline, scores, evidence with excerpts, review, decision,
    audit and CRM result. With the code, any run; without it, a public sample only,
    redacted."""
    payload = _run_payload(run_id)
    return jsonify(payload) if payload else _run_not_found()


def _run_payload(run_id: str) -> dict | None:
    """The whole answer about one run, read over one database connection. None when there
    is no such run or the viewer may not see it. A decision answers with the same."""
    with _repo().reading(run_id) as saved:
        run = saved.get_run(run_id)
        if not run or not (_owner() or saved.is_public_sample(run_id)):
            return None
        return _viewer_payload(_full_run(view_of(saved, run), run))


def _full_run(repo, run: dict) -> dict:
    from edge.public_view import evidence, scoring

    run_id = run["run_id"]
    payload = _status_payload(run, repo)
    payload["org_name"] = run["org_name"]
    payload["principal_name"] = run["principal_name"]
    payload["evidence"] = evidence(repo, run_id)
    payload["review"] = repo.get_artifact(run_id, "review")
    payload["resources"] = repo.get_artifact(run_id, "resources")
    payload["scoring"] = scoring(repo, run_id)
    # Decision 0012 need matrix as stored: verified quotes only, never whole sources.
    # Interim shape (E2 step 4); step 7 settles the API fields with the outcome.
    payload["need_matrix"] = repo.get_artifact(run_id, "need_matrix")
    payload["outcome"] = repo.get_artifact(run_id, "outcome")
    payload["cross_check"] = repo.get_artifact(run_id, "cross_check")
    # The Researcher's plan, steps, findings and outcome before and after (decision 0014).
    payload["research"] = repo.get_artifact(run_id, "research")
    payload["override"] = repo.get_artifact(run_id, "override")
    # What approving will do: whether anything is really sent to the CRM.
    payload["crm"] = crm_status()
    payload["public_sample"] = repo.is_public_sample(run_id)
    return payload | _run_extras(repo, run_id, payload)


def _run_extras(repo, run_id: str, payload: dict) -> dict:
    """Open items for every outcome, links behind public sources, evidence strength and
    the pushed Zoho lead (owner, 2026-12-26)."""
    from edge.crm import crm_lead
    from edge.outreach import client_rejected_requirements, open_items
    from edge.public_view import evidence_strength, source_links
    from edge.run_view import reasons

    outcome, matrix, cc = payload["outcome"], payload["need_matrix"], payload["cross_check"]
    items = open_items(outcome, matrix, client_rejected_requirements(matrix, cc)) if outcome else []
    zoho = repo.get_artifact(run_id, "zoho")
    run = repo.get_run(run_id)
    links = source_links(repo, run_id, matrix)
    return {
        "open_items": items,
        "sources": links,
        "evidence_strength": evidence_strength(cc, matrix),
        "crm_lead": crm_lead(zoho),
        "reasons": reasons(cc, matrix, outcome, links),
        **_decided(repo, run),
        "agent_results": (times := _agent_results(repo, run, repo.get_state(run_id))),
        "result": _result(repo, run, times, links),
    }


def _result(repo, run: dict, times: list[dict], links: list[dict]) -> dict | None:
    """What the Result page shows (edge/result_view.py), and the latest finished analysis of
    the same prospect and selling company when this is not it. None until there is a result."""
    from edge import result_view, run_list

    if run_list.kind(run["status"]) not in ("waiting", "decided"):
        return None
    key = run_list.prospect_key(run["org_name"], run["principal_name"])
    heads = repo.list_run_heads(None if _owner() else repo.public_run_ids())
    latest = run_list.latest_finished(
        [h for h in heads if run_list.prospect_key(h["org_name"], h["principal_name"]) == key]
    )
    other = None
    if latest and latest["run_id"] != run["run_id"]:
        outcome = repo.get_artifact(latest["run_id"], "outcome") or {}
        other = {"run_id": latest["run_id"], "created_at": latest["created_at"],
                 "outcome": outcome.get("outcome")}  # fmt: skip
    return result_view.public(result_view.load(repo, run, times, links)) | {"latest": other}


def _decided(repo, run: dict) -> dict:
    """The final decision, any changed outcome and the Zoho result, together; what a person
    may decide; the lead that would be sent now; and the Finished page."""
    from edge import decision_words, finished, sync
    from edge.run_view import final_result

    run_id = run["run_id"]
    decision = repo.get_decision(run_id)
    kinds = ("outcome", "override", "pipeline", "zoho")
    a = {k: repo.get_artifact(run_id, k) for k in kinds}
    words = decision_words.load(repo, run, decision, a)
    final = final_result(run, decision, **a, words=words)
    a["outreach"] = repo.get_artifact(run_id, "outreach")
    syncing = sync.view(repo, run_id)
    # The Sync page stays under the box until the report is there or left out.
    on_sync = run["status"] == "approved" or (syncing or {}).get("state") in sync.OPEN
    return {
        "final": final,
        "deciding": finished.RULES if run["status"] == "awaiting_approval" else None,
        "lead": _lead_now(repo, run) if on_sync else None,
        "sync": syncing,
        "finished": finished.view(
            run, decision, a, words, decision_words.sent_time(repo, run_id, a["zoho"])
        ),
    }


def _lead_now(repo, run: dict) -> dict | None:
    """The lead Zoho would receive now, from the code that sends it. None for an outcome
    that is never sent."""
    from edge.crm import lead_preview
    from edge.decision_words import SYNCED
    from edge.graph import build_lead, final_outcome

    if final_outcome(repo, run["run_id"]) not in SYNCED:
        return None
    return lead_preview(build_lead(repo, run["run_id"], run["org_name"]))


AGENT_ARTIFACTS = ("need_matrix", "outcome", "cross_check", "research", "review", "report",
                   "outreach")  # fmt: skip


def _agent_results(repo, run: dict, state: dict, artifacts: dict | None = None) -> list[dict]:
    """Each agent's times and a one-line result, built by code from stored data."""
    from edge.progress import agent_times, stages
    from edge.run_view import agent_results

    run_id = run["run_id"]
    active = run["status"] in ACTIVE_STATUSES
    if artifacts is None:
        artifacts = repo.artifacts_for([run_id], AGENT_ARTIFACTS).get(run_id, {})
    now = _now()
    rows = stages(state.get("timeline") or [], active, now, run["status"] == "stopped")
    times = agent_times(rows, now)
    return agent_results(times, artifacts, repo.source_counts(run_id))


def _tries(repo, run: dict) -> int | None:
    """How often the AI was asked before the run failed, as saved with its error."""
    if run["fail_reason"] != "ai_busy":
        return None
    rows = [e for e in repo.list_errors(run["run_id"]) if e["error_id"] == run["error_id"]]
    tries = (rows[0].get("context") or {}).get("tries") if rows else None
    return tries if isinstance(tries, int) else None


@app.route("/api/runs/<run_id>/progress", methods=["GET"])
def get_run_progress(run_id):
    """A light view for polling while a run is in progress: stages with status and times,
    the current agent and tool, each agent's first start and short findings. Never
    builds the evidence. Same privacy as GET /api/runs/<run_id>."""
    from edge.progress import progress

    repo = _repo()
    run = repo.get_run(run_id)
    if not _visible(run):
        return _run_not_found()
    from edge.run_view import agent_results

    repo = view_of(repo, run)
    artifacts = repo.artifacts_for([run_id], AGENT_ARTIFACTS).get(run_id, {})
    body = progress(
        run,
        repo.get_state(run_id),
        repo.list_steps(run_id),
        artifacts,
        run["status"] in ACTIVE_STATUSES,
        _now(),
        repo.list_audit(run_id) if run["status"] == "stopped" else [],
        _tries(repo, run),
        _owner(),
    )
    body["agent_times"] = agent_results(body["agent_times"], artifacts, repo.source_counts(run_id))
    return jsonify(body | _ending(run) | {"read_only": not _owner()})


@app.route("/api/runs/<run_id>/errors", methods=["GET"])
@require_access
def get_run_errors(run_id):
    """The run's error log: time, stage, agent, error type and a safe message only."""
    from edge.public_view import safe_errors

    repo = _repo()
    if not repo.get_run(run_id):
        return _run_not_found()
    return jsonify({"run_id": run_id, "errors": safe_errors(repo.list_errors(run_id))})


@app.route("/api/audit", methods=["GET"])
def get_audit():
    """Audit events across runs, newest first: all runs with the code; public samples
    only without it, with approver names hidden. ?limit= (1-500, default 100)."""
    from edge.public_view import redact_audit

    try:
        limit = min(500, max(1, int(request.args.get("limit", 100))))
    except ValueError:
        limit = 100
    repo = _repo()
    owner = _owner()
    events = []
    for e in repo.list_audit_all(limit, None if owner else repo.public_run_ids()):
        events += without_outcome_events([e]) if e.pop("run_status") == "stopped" else [e]
    events = with_sources(events)
    return jsonify({"events": events if owner else redact_audit(events), "read_only": not owner})


@app.route("/api/runs/<run_id>/public", methods=["POST"])
@require_access
def set_public_sample(run_id):
    """Turn a run's public-sample setting on or off (access code only). Body
    {"public": true|false}. Recorded in the audit log."""
    data = request.get_json(silent=True)
    public = data.get("public") if isinstance(data, dict) else None
    if not isinstance(public, bool):
        return jsonify({"success": False, "error": '"public" must be true or false.'}), 400
    repo = _repo()
    if not repo.get_run(run_id):
        return _run_not_found()
    repo.set_public_sample(run_id, public)
    repo.add_audit(run_id, "visibility", "", {"public_sample": public})
    return jsonify({"run_id": run_id, "public_sample": public})


@app.route("/api/access/verify", methods=["POST"])
@require_access
def verify_access():
    """Lets the UI check a code before using it (wrong codes count)."""
    return jsonify({"success": True})


@app.route("/api/access/proxy-info", methods=["GET"])
@require_access
def access_proxy_info():
    """Owner-only: the X-Forwarded-For chain this server receives, masked, and which
    entry the wrong-code limit uses. Never logged or stored."""
    resp = jsonify(proxy_info(request))
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _decide(run_id: str, decision: str):
    """Record a human decision and resume the run's workflow. An approved Pursue or Qualify
    Further then waits for the Zoho sign-in (POST .../crm/connect); any other outcome and a
    rejection end the run. The answer carries the run as it is now."""
    from edge.graph import DecisionConflict, DecisionRefused, RunNotFound

    data = request.get_json(silent=True) or {}
    actor, reason = data.get("actor", ""), data.get("reason", "")
    to, why = data.get("override_outcome") or "", data.get("override_reason") or ""
    if not all(isinstance(v, str) for v in (actor, reason, to, why)):
        return jsonify(
            {"success": False, "error": "actor, reason and the override must be text."}
        ), 400
    try:
        result = _workflow().decide(run_id, decision, actor, reason, to or None, why)
    except RunNotFound as e:
        return jsonify({"success": False, "error": str(e)}), 404
    except DecisionConflict as e:  # decided already, maybe in another tab: show that
        return jsonify({"success": False, "error": str(e), "run": _run_payload(run_id)}), 409
    except DecisionRefused as e:
        return jsonify({"success": False, "error": str(e)}), 400
    return jsonify({"success": True, **result, "run": _run_payload(run_id)})


# ── Zoho CRM login (India), one token per push ──────────────────────────────
def _zoho_oauth():
    from edge.crm import ZohoOAuth

    return ZohoOAuth()


def _crm_login_link(run_id: str) -> str:
    """A Zoho login URL carrying a new single-use state (10 minutes)."""
    oauth = _zoho_oauth()  # raises CrmConfigError before a state is created
    return oauth.authorize_url(_repo().create_oauth_state(run_id))


# Where Zoho's sign-in returns the browser, with ?crm=<result>: the run's Decide and Sync
# page (owner, 2026-12-27). One place, so the callback never changes.
CRM_RETURN_PATH = "/runs/{run_id}/decision"
NEVER_SENT = "This outcome isn\u2019t synced to Zoho CRM."
CRM_BUSY = "The sync with Zoho is going on; try again in a moment."


@app.route("/api/runs/<run_id>/crm/skip", methods=["POST"])
@require_access
def crm_skip(run_id):
    """Finish without syncing, or, when the lead is there and its report is not, without the
    report. Body {"actor", "reason"?}. Works whatever the Zoho setting; when Zoho sync is off,
    approval already finished the run, and that is returned as it is."""
    from edge import sync
    from edge.graph import MAX_ACTOR_LEN, DecisionConflict, DecisionRefused, RunNotFound

    data = request.get_json(silent=True) or {}
    actor, reason = data.get("actor", ""), data.get("reason", "")
    if not all(isinstance(v, str) for v in (actor, reason)):
        return jsonify({"success": False, "error": "actor and reason must be text."}), 400
    repo = _repo()
    run = repo.get_run(run_id)
    if not run:
        return _run_not_found()
    crm = (repo.get_artifact(run_id, "pipeline") or {}).get("crm") or {}
    if run["status"] == "completed" and crm.get("status") == "off":
        return jsonify({"success": True, "run_id": run_id, "status": "completed",
                        "already_finished": True, "run": _run_payload(run_id)})  # fmt: skip
    if not sync.claim(run_id):
        return jsonify({"success": False, "error": CRM_BUSY, "run": _run_payload(run_id)}), 409
    try:
        if sync.waits_for_report(repo, run_id, mine=True):
            if not actor.strip() or len(actor.strip()) > MAX_ACTOR_LEN:
                raise DecisionRefused(f"Say who decides (1 to {MAX_ACTOR_LEN} characters).")
            sync.finish_without_report(repo, run_id, actor.strip())
            result = {"run_id": run_id, "status": run["status"]}
        else:
            result = _workflow().finish_without_sending(run_id, actor, reason)
    except RunNotFound:
        return _run_not_found()
    except DecisionConflict as e:
        return jsonify({"success": False, "error": str(e), "run": _run_payload(run_id)}), 409
    except DecisionRefused as e:
        return jsonify({"success": False, "error": str(e)}), 400
    finally:
        sync.release(run_id)
    return jsonify({"success": True, **result, "run": _run_payload(run_id)})


@app.route("/api/runs/<run_id>/crm/preview", methods=["GET"])
@require_access
def crm_preview(run_id):
    """The exact Lead fields Zoho would receive if sent now, from the same code as the
    push. Nothing is sent. Reflects an override once one is recorded."""
    from edge.crm import crm_mode

    repo = _repo()
    run = repo.get_run(run_id)
    if not run:
        return _run_not_found()
    if run["status"] not in RESULT_STATUSES or not repo.get_artifact(run_id, "pipeline"):
        return jsonify({"success": False, "error": "The analysis has not finished."}), 409
    lead = _lead_now(repo, run)
    if not lead:
        return jsonify({"success": False, "error": NEVER_SENT}), 409
    return jsonify({"run_id": run_id, "crm_mode": crm_mode(), "lead": lead})


@app.route("/api/runs/<run_id>/crm/sync", methods=["GET"])
@require_access
def crm_sync(run_id):
    """Where the sync stands; the page asks every second. Once it has ended, the answer
    carries the run as it is now, so nothing is asked twice."""
    from edge import sync

    repo = _repo()
    if not repo.get_run(run_id):
        return _run_not_found()
    state = sync.view(repo, run_id)
    ended = not state or state["state"] != sync.RUNNING
    return jsonify({"sync": state, "run": _run_payload(run_id) if ended else None})


@app.route("/api/runs/<run_id>/crm/connect", methods=["POST"])
@require_access
def crm_connect(run_id):
    """A fresh Zoho sign-in link: to sync an approved run, or to attach the report to a lead
    that is already there."""
    from edge import sync
    from edge.crm import CrmConfigError

    repo = _repo()
    if not repo.get_run(run_id):
        return jsonify({"success": False, "error": "Run not found."}), 404
    if not sync.may_start(repo, _workflow(), run_id):
        error = "This run is not waiting for a Zoho login."
        return jsonify({"success": False, "error": error, "run": _run_payload(run_id)}), 409
    try:
        url = _crm_login_link(run_id)
    except CrmConfigError as e:
        logger.error("Zoho login unavailable: %s", e)
        return jsonify({"success": False, "error": "Zoho CRM is not configured."}), 503
    return jsonify({"success": True, "run_id": run_id, "authorize_url": url})


@app.route("/api/crm/zoho/callback", methods=["GET"])
def zoho_callback():
    """Zoho redirects here after the sign-in. The single-use state names the run; the code is
    exchanged for one access token, and the sync starts in the background (edge/sync.py).
    Redirects at once (relative, same origin) to the run's page, with what happened."""
    from flask import redirect

    from edge import sync
    from edge.crm import CrmConfigError, CrmLoginRefused

    repo = _repo()
    state = request.args.get("state", "")
    run_id = repo.consume_oauth_state(state)
    if not run_id:
        # An expired sign-in goes back to its own run; an unknown or reused one goes home.
        info = repo.oauth_state_info(state)
        if info and info["expired"] and not info["used"]:
            repo.add_audit(info["run_id"], "crm_login_failed", "", {"reason": "expired"})
            return redirect(CRM_RETURN_PATH.format(run_id=info["run_id"]) + "?crm=expired")
        return redirect("/?crm=invalid_state")

    def back(result: str):
        return redirect(CRM_RETURN_PATH.format(run_id=run_id) + f"?crm={result}")

    def failed(reason: str):
        repo.add_audit(run_id, "crm_login_failed", "", {"reason": reason})
        return back(reason)

    wf = _workflow()
    if not sync.claim(run_id):  # a job is going on already: show that one
        return back("started")
    started = False
    try:
        if not sync.may_start(repo, wf, run_id, mine=True):
            return back("not_waiting")
        if request.args.get("error"):
            return failed("cancelled")
        code = request.args.get("code", "")
        if not code or len(code) > 1000:
            return failed("missing_code")
        oauth = None

        def sign_in():
            nonlocal oauth
            oauth = _zoho_oauth()
            oauth.check_region(request.args.get("location"), request.args.get("accounts-server"))
            return oauth.exchange(code)

        given, error = sync.attempt(sign_in)
        if isinstance(error, CrmLoginRefused):
            return failed("other_region")
        if error:
            sync.log(repo, run_id, "sign_in", error)
            if isinstance(error, CrmConfigError):
                return failed("not_configured")
            sync.fail_sign_in(repo, run_id, error)
            return failed("no_access")
        token, api_domain = given
        try:
            repo.add_audit(run_id, "crm_sync_started", "", {})
            sync.start(repo, wf, run_id, oauth, token, api_domain)
            started = True
        finally:
            if not started:
                oauth.revoke(token)
        return back("started")
    finally:
        if not started:
            sync.release(run_id)


@app.route("/api/runs/<run_id>/approve", methods=["POST"])
@require_access
def approve_run(run_id):
    return _decide(run_id, "approve")


@app.route("/api/runs/<run_id>/reject", methods=["POST"])
@require_access
def reject_run(run_id):
    return _decide(run_id, "reject")


_DOWNLOAD = re.compile(
    r"^(partial_report|report|review|state|steps|zoho|pipeline|toollog|outreach|errors)_(.+)\.(json|jsonl)$"
)


def _download_body(run_id: str, kind: str):
    repo = view_of(_repo(), _repo().get_run(run_id))
    if kind == "state":
        return repo.get_state(run_id)
    if kind == "steps":
        return repo.list_steps(run_id)
    if kind == "toollog":
        return repo.list_tool_logs(run_id)
    if kind == "errors":
        from edge.public_view import safe_errors

        return safe_errors(repo.list_errors(run_id))
    return repo.get_artifact(run_id, kind)


@app.route("/api/download/<path:filename>", methods=["GET"])
@require_access
def download_file(filename):
    """Legacy file names (e.g. report_<org>.json) served from the repository.
    Pass ?run_id=... to pick a specific run; default is the org's latest run."""
    m = _DOWNLOAD.match(filename)
    if not m:
        return jsonify({"error": "Unknown download."}), 404
    kind, org_name, ext = m.groups()
    run_id = request.args.get("run_id")
    if not run_id:
        run = _repo().latest_run_for_org(org_name)
        run_id = run["run_id"] if run else None
    body = _download_body(run_id, kind) if run_id else None
    if body is None:
        return jsonify({"error": f"File '{filename}' not found."}), 404
    if ext == "jsonl" and isinstance(body, list):
        text = "\n".join(json.dumps(x, ensure_ascii=False) for x in body) + "\n"
    else:
        text = json.dumps(body, indent=2, ensure_ascii=False)
    return Response(
        text,
        mimetype="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.route("/api/outreach/<path:org_name>", methods=["GET"])
@require_access
def get_outreach(org_name):
    """Outreach JSON from the org's latest run, if it was drafted. Kept for older clients;
    use /api/runs/<run_id>/outreach for a specific run."""
    run = _repo().latest_run_for_org(org_name)
    data = view_of(_repo(), run).get_artifact(run["run_id"], "outreach") if run else None
    if data is None:
        return jsonify({"error": f"No outreach found for '{org_name}'."}), 404
    return jsonify(data)


@app.route("/api/runs/<run_id>/outreach", methods=["GET"])
@require_access
def get_run_outreach(run_id):
    """This run's email drafts and the contact details found for it. Signed-in people only,
    also for a public sample (owner, 2027-01-02). The first-call questions are in the run's
    `result`, for every analysis."""
    run = _repo().get_run(run_id)
    if not run:
        return _run_not_found()
    repo = view_of(_repo(), run)
    data = repo.get_artifact(run_id, "outreach")
    if data is None:
        return jsonify({"error": "No outreach found for this run."}), 404
    return jsonify(data | {"contacts": repo.get_artifact(run_id, "contacts")})


@app.route("/api/runs/<run_id>/report.pdf", methods=["GET"])
@require_access
def get_run_report(run_id):
    """The final report as a PDF, made now from saved data and never stored. Signed-in people
    only, also for a public sample; only for an analysis with a result."""
    from edge import report
    from edge.report_pdf import report_pdf

    repo = _repo()
    run = repo.get_run(run_id)
    if not run:
        return _run_not_found()
    if run["status"] not in RESULT_STATUSES or not repo.get_artifact(run_id, "pipeline"):
        return jsonify({"success": False, "error": "This analysis has no result."}), 409
    try:
        data, name = report_pdf(repo, run), report.file_name(run)
    except Exception as e:  # recorded like any error; the result and the decision are saved
        log_error("report_pdf", "api", e, {"run_id": run_id}, repo=repo)
        return jsonify({"success": False, "error": REPORT_ERROR}), 500
    resp = send_file(
        BytesIO(data), mimetype="application/pdf", as_attachment=True, download_name=name
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/healthz", methods=["GET"])
@app.route("/api/healthz", methods=["GET"])
def healthz():
    """Liveness plus a database round trip."""
    from sqlalchemy import text

    try:
        with _repo().engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return jsonify({"status": "ok", "database": "ok"})
    except Exception as e:
        logger.error("healthz database check failed: %s", type(e).__name__)
        return jsonify({"status": "degraded", "database": "error"}), 503


@app.route("/api/version", methods=["GET"])
def version():
    # EDGE_GIT_SHA when set; otherwise the commit Render sets on every deploy.
    sha = os.getenv("EDGE_GIT_SHA") or os.getenv("RENDER_GIT_COMMIT") or None
    return jsonify({"version": edge.__version__, "git_sha": sha})


@app.route("/api/health", methods=["GET"])
def health():
    active = _repo().active_run()
    return jsonify(
        {
            "status": "ok",
            "pipeline_running": bool(active),
            # The company being analysed is shown only with the code.
            "current_org": active["org_name"] if active and _owner() else None,
        }
    )


def startup() -> None:
    """Check required settings, migrate the database, end the runs a restart left active,
    and delete files past the retention period."""
    import config

    config.check_required()
    init_db()
    repo = get_repository()
    interrupted = end_interrupted(repo)
    if interrupted:
        logger.warning("%d interrupted runs ended at startup", interrupted)
    edge_files.clean_up(repo, _retention_days())


def warm_up() -> None:
    """Load what the first decision and the first report need, in the background, so nobody
    waits for it: the workflow engine with its checkpointer, and the PDF module. Then finish
    what a stopped server left half done."""
    try:
        flow = _workflow()
        import edge.report_pdf  # noqa: F401

        logger.info("the workflow engine and the PDF module are loaded")
        if settled := flow.settle():
            logger.info("%d decided runs were finished after the restart", settled)
    except Exception:  # the request that needs it loads it again and reports what fails
        logger.exception("loading ahead did not work")


def warm_up_in_background() -> None:
    threading.Thread(target=warm_up, name="warm-up", daemon=True).start()


if __name__ == "__main__":
    import config
    from edge.console import force_utf8

    force_utf8("stdout", "stderr")  # Windows: redirected output is cp1252 otherwise
    configure_logging()
    try:
        startup()
    except config.ConfigError as e:
        raise SystemExit(f"EDGE did not start: {e}") from None
    warm_up_in_background()
    app.run(debug=False, port=5000, threaded=True)
