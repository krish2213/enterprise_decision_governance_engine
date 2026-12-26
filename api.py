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

from dotenv import load_dotenv
from flask import Flask, Response, g, jsonify, request
from flask_cors import CORS

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import edge  # noqa: E402
from edge import files as edge_files  # noqa: E402
from edge.access import is_owner, require_access  # noqa: E402
from edge.crm import crm_status  # noqa: E402
from edge.errors import public_message, safe_message  # noqa: E402
from edge.logging_setup import configure_logging, request_id_var  # noqa: E402
from edge.repository import ACTIVE_STATUSES, get_repository, init_db  # noqa: E402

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
    return resp


@app.teardown_request
def _reset_request_id(_exc):
    token = getattr(g, "request_token", None)
    if token is not None:
        request_id_var.reset(token)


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
@app.route("/api/upload/principal", methods=["POST"])
@require_access
def upload_principal():
    if not edge_files.uploads_enabled():
        return jsonify({"success": False, "error": "Uploads are disabled on this deployment."}), 403
    if "file" not in request.files:
        return jsonify({"success": False, "error": "No file provided"}), 400
    file = request.files["file"]
    try:
        filename = edge_files.sanitize_filename(file.filename)
        data = file.read()
        read = edge_files.validate_upload(data, filename)
    except ValueError as e:
        return jsonify({"success": False, "error": f"Invalid file: {e}"}), 400
    try:
        import tempfile

        from rag.doc_loader import PRINCIPAL_SCOPE, embed_and_store_documents

        # Index only this file. Chunks live in the database (the host's disk is not
        # kept), so the file itself is not kept either.
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, filename), "wb") as f:
                f.write(data)
            embed_and_store_documents(tmp, PRINCIPAL_SCOPE, repo=_repo())
        return jsonify(
            {
                "success": True,
                "filename": filename,
                "read": read,
                "message": f'"{filename}" uploaded and indexed successfully.',
            }
        )
    except Exception as e:
        log_error("upload_principal", "api", e, {"filename": filename})
        return jsonify({"success": False, "error": f"Indexing failed: {public_message(e)}"}), 500


@app.route("/api/upload/client", methods=["POST"])
@require_access
def upload_client():
    """Stage a client document. It is attached only to the run whose /api/run request
    lists its upload_id, and indexed only for that run."""
    if not edge_files.uploads_enabled():
        return jsonify({"success": False, "error": "Uploads are disabled on this deployment."}), 403
    if "file" not in request.files:
        return jsonify({"success": True, "skipped": True, "message": "No file — skipped."})
    file = request.files["file"]
    try:
        safe_name = edge_files.sanitize_filename(file.filename)
        data = file.read()
        read = edge_files.validate_upload(data, safe_name)
    except ValueError as e:
        return jsonify({"success": False, "error": f"Invalid file: {e}"}), 400
    stored_name, path = edge_files.stage_upload(data, safe_name)
    upload_id = _repo().create_upload(
        file.filename or safe_name, stored_name, path, len(data), edge_files.sha256_bytes(data)
    )
    return jsonify(
        {
            "success": True,
            "filename": stored_name,
            "upload_id": upload_id,
            "read": read,
            "message": f'"{stored_name}" uploaded. It will be used by the run you start next.',
        }
    )


# ── runs ────────────────────────────────────────────────────────────────────
def _run_pipeline(run_id: str, org_name: str, principal_company_name: str, uploads: list):
    from edge import resources

    repo = _repo()
    sampler = None
    try:
        repo.update_run(run_id, status="running", current_stage="initializing")
        if uploads:
            from edge.embeddings import use_run
            from rag.doc_loader import embed_and_store_documents

            folder = edge_files.move_uploads_to_run(run_id, uploads)
            with use_run(run_id):  # embedding requests are counted against this run
                embed_and_store_documents(folder, run_id, repo=repo)
        # Analysis (all 7 agents) runs inside the workflow and stops at approval.
        with resources.AnonSampler() as sampler:
            _workflow().start(run_id, org_name, principal_company_name)
    except Exception as e:
        log_error("pipeline", "api", e, {"run_id": run_id, "org_name": org_name})
        repo.fail_run(run_id, public_message(f"{type(e).__name__}: {e}"), stage="failed")
    finally:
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
    upload_ids = data.get("upload_ids") or None
    if not org_name:
        return jsonify({"success": False, "error": "org_name is required."}), 400
    if len(org_name) > 200 or len(principal_company_name) > 200:
        return jsonify({"success": False, "error": "Names must be at most 200 characters."}), 400
    if any(ord(ch) < 32 for ch in org_name + principal_company_name):
        return jsonify(
            {"success": False, "error": "Names must not contain control characters."}
        ), 400
    if upload_ids is not None and not (
        isinstance(upload_ids, list) and all(isinstance(u, str) for u in upload_ids)
    ):
        return jsonify({"success": False, "error": "upload_ids must be a list of strings."}), 400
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
        run_id = repo.create_run(org_name, principal_company_name)
    uploads = repo.claim_uploads(run_id, upload_ids)
    _start_thread(run_id, org_name, principal_company_name, uploads)
    return jsonify(
        {
            "success": True,
            "org_name": org_name,
            "run_id": run_id,
            "client_documents": len(uploads),
        }
    )


_EMPTY_STATUS = {
    "run_id": None,
    "status": None,
    "review_status": None,
    "running": False,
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
    "partial_output": None,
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


def _status_payload(run: dict) -> dict:
    repo = _repo()
    run_id = run["run_id"]
    state = repo.get_state(run_id)
    pipeline = repo.get_artifact(run_id, "pipeline")
    partial = repo.get_artifact(run_id, "partial_report")
    errors = repo.list_errors(run_id)
    # A result is viewable once analysis has finished, whatever the decision.
    is_complete = run["status"] in RESULT_STATUSES and bool(pipeline)
    is_failed = run["status"] == "failed"
    stage = "complete" if is_complete else "failed" if is_failed else "initializing"
    recovered = [e for e in errors if e["resolved"]]
    return {
        "run_id": run_id,
        "status": run["status"],
        "review_status": run["review_status"],
        "running": run["status"] in ACTIVE_STATUSES,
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
        "audit": repo.list_audit(run_id),
        "pipeline_output": pipeline if is_complete else None,
        "partial_output": partial if is_failed else None,
        "errors": _safe_error_rows([e for e in errors if not e["resolved"]][-10:]),
        "recovered_errors": _safe_error_rows(recovered),
        "has_recovery": bool(recovered) and is_complete,
        "error_message": safe_message(run["error_message"]) if run["error_message"] else None,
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


@app.route("/api/runs", methods=["GET"])
def list_runs():
    """Past runs, newest first: all with the code; for visitors, public samples only."""
    from edge.needs import evidence_summary
    from edge.public_view import cross_check_counts, evidence_strength, run_summary

    repo = _repo()
    public = repo.public_run_ids()
    runs = repo.list_runs(limit=50, run_ids=None if _owner() else public)
    ids = [r["run_id"] for r in runs]
    arts = repo.artifacts_for(ids, ("pipeline", "need_matrix", "cross_check"))
    states = repo.states_for(ids)
    rows = []
    for run in runs:
        rid = run["run_id"]
        a = arts.get(rid, {})
        row = run_summary(run, a.get("pipeline"), repo.get_decision(rid), rid in public)
        matrix, cc = a.get("need_matrix"), a.get("cross_check")
        claims = evidence_summary(matrix) if matrix else None
        row |= {
            "run_seconds": _run_seconds(run, states.get(rid) or {}),
            "claims_verified": claims["verified"] if claims else None,
            "claims_total": claims["total"] if claims else None,
            "cross_check": cross_check_counts(cc),
            "evidence_strength": evidence_strength(cc, matrix),
        }
        rows.append(row)
    return jsonify({"runs": rows, "read_only": not _owner()})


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
    from edge.public_view import evidence, scoring

    repo = _repo()
    run = repo.get_run(run_id)
    if not _visible(run):
        return _run_not_found()
    payload = _status_payload(run)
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
    payload |= _run_extras(repo, run_id, payload)
    return jsonify(_viewer_payload(payload))


def _run_extras(repo, run_id: str, payload: dict) -> dict:
    """Open items for every outcome, links behind public sources, evidence strength and
    the pushed Zoho lead (owner, 2026-12-26)."""
    from edge.crm import crm_lead
    from edge.outreach import client_rejected_requirements, open_items
    from edge.public_view import evidence_strength, source_links

    outcome, matrix, cc = payload["outcome"], payload["need_matrix"], payload["cross_check"]
    items = open_items(outcome, matrix, client_rejected_requirements(matrix, cc)) if outcome else []
    return {
        "open_items": items,
        "sources": source_links(repo, run_id, matrix),
        "evidence_strength": evidence_strength(cc, matrix),
        "crm_lead": crm_lead(repo.get_artifact(run_id, "zoho")),
    }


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
    kinds = ("need_matrix", "outcome", "cross_check", "research")
    artifacts = repo.artifacts_for([run_id], kinds).get(run_id, {})
    body = progress(
        run,
        repo.get_state(run_id),
        repo.list_steps(run_id),
        artifacts,
        run["status"] in ACTIVE_STATUSES,
        _now(),
    )
    return jsonify(body | {"read_only": not _owner()})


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
    events = repo.list_audit_all(limit, None if owner else repo.public_run_ids())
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


def _decide(run_id: str, decision: str):
    """Record a human decision and resume the run's workflow. Approve pushes the lead
    to the CRM; reject ends the run. The access code guards this from Phase E."""
    from edge.graph import DecisionConflict, DecisionRefused, RunNotFound

    data = request.get_json(silent=True) or {}
    actor, reason = data.get("actor", ""), data.get("reason", "")
    to, why = data.get("override_outcome") or "", data.get("override_reason") or ""
    if not all(isinstance(v, str) for v in (actor, reason, to, why)):
        return jsonify(
            {"success": False, "error": "actor, reason and the override must be text."}
        ), 400
    if len(reason) > 2000:
        return jsonify({"success": False, "error": "reason must be at most 2000 characters."}), 400
    try:
        result = _workflow().decide(run_id, decision, actor, reason, to or None, why)
    except RunNotFound as e:
        return jsonify({"success": False, "error": str(e)}), 404
    except DecisionConflict as e:
        return jsonify({"success": False, "error": str(e)}), 409
    except DecisionRefused as e:
        return jsonify({"success": False, "error": str(e)}), 400
    if result["crm"].get("status") == "awaiting_crm_login":
        from edge.crm import CrmConfigError

        try:
            result["crm"]["authorize_url"] = _crm_login_link(run_id)
        except CrmConfigError as e:
            logger.error("Zoho login unavailable: %s", e)
            result["crm"]["error"] = "Zoho CRM is not configured on this server."
    return jsonify({"success": True, **result})


# ── Zoho CRM login (India), one token per push ──────────────────────────────
def _zoho_oauth():
    from edge.crm import ZohoOAuth

    return ZohoOAuth()


def _crm_login_link(run_id: str) -> str:
    """A Zoho login URL carrying a new single-use state (10 minutes)."""
    oauth = _zoho_oauth()  # raises CrmConfigError before a state is created
    return oauth.authorize_url(_repo().create_oauth_state(run_id))


@app.route("/api/runs/<run_id>/crm/connect", methods=["POST"])
@require_access
def crm_connect(run_id):
    """A fresh Zoho login link for an approved run (after expiry, cancel or failure)."""
    from edge.crm import CrmConfigError

    if not _repo().get_run(run_id):
        return jsonify({"success": False, "error": "Run not found."}), 404
    if not _workflow().waiting_for_crm(run_id):
        return jsonify(
            {"success": False, "error": "This run is not waiting for a Zoho login."}
        ), 409
    try:
        url = _crm_login_link(run_id)
    except CrmConfigError as e:
        logger.error("Zoho login unavailable: %s", e)
        return jsonify({"success": False, "error": "Zoho CRM is not configured."}), 503
    return jsonify({"success": True, "run_id": run_id, "authorize_url": url})


@app.route("/api/crm/zoho/callback", methods=["GET"])
def zoho_callback():
    """Zoho redirects here after login. The single-use state names the run; the code
    is exchanged for one access token, the lead is pushed, and the token is revoked.
    Redirects (relative, same origin) to the run page with the outcome."""
    from flask import redirect

    from edge.crm import CrmConfigError, CrmLoginRefused, push_with_code
    from edge.graph import build_lead

    repo = _repo()
    run_id = repo.consume_oauth_state(request.args.get("state", ""))
    if not run_id:
        return redirect("/?crm=invalid_state")

    def back(outcome: str):
        return redirect(f"/runs/{run_id}?crm={outcome}")

    def login_failed(reason: str):
        repo.add_audit(run_id, "crm_login_failed", "", {"reason": reason})

    wf = _workflow()
    if not wf.waiting_for_crm(run_id):
        return back("not_waiting")
    if request.args.get("error"):
        login_failed("cancelled")
        return back("cancelled")
    try:
        oauth = _zoho_oauth()
    except CrmConfigError as e:
        logger.error("Zoho login unavailable: %s", e)
        login_failed("not_configured")
        return back("failed")
    try:
        oauth.check_data_centre(request.args.get("location"), request.args.get("accounts-server"))
    except CrmLoginRefused:
        login_failed("india_only")
        return back("india_only")
    code = request.args.get("code", "")
    if not code or len(code) > 1000:
        login_failed("missing_code")
        return back("failed")
    run = repo.get_run(run_id)
    result = push_with_code(oauth, code, build_lead(repo, run_id, run["org_name"]))
    wf.complete_crm(run_id, result)
    return back("pushed" if result.get("status") == "success" else "failed")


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
    repo = _repo()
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


@app.route("/api/check/principal", methods=["GET"])
def check_principal():
    from rag.doc_loader import PRINCIPAL_SCOPE

    chunks = _repo().count_chunks(PRINCIPAL_SCOPE)
    ready = chunks > 0
    return jsonify({"ready": ready, "has_docs": ready, "has_vectors": ready, "chunks": chunks})


@app.route("/api/outreach/<path:org_name>", methods=["GET"])
@require_access
def get_outreach(org_name):
    """Outreach JSON from the org's latest run, if it was drafted. Kept for older clients;
    use /api/runs/<run_id>/outreach for a specific run."""
    run = _repo().latest_run_for_org(org_name)
    data = _repo().get_artifact(run["run_id"], "outreach") if run else None
    if data is None:
        return jsonify({"error": f"No outreach found for '{org_name}'."}), 404
    return jsonify(data)


@app.route("/api/runs/<run_id>/outreach", methods=["GET"])
def get_run_outreach(run_id):
    """Outreach JSON of this run, if it was drafted. Approval and the UI use this, never
    the company's latest run (owner, 2026-12-26). With the code, any run; without it, a
    public sample only, and a private run answers like a missing one."""
    run = _repo().get_run(run_id)
    if not _visible(run):
        return _run_not_found()
    data = _repo().get_artifact(run_id, "outreach")
    if data is None:
        return jsonify({"error": "No outreach found for this run."}), 404
    return jsonify(data)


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
    """Check required settings, migrate the database, fail runs left 'running' by a
    restart, and delete per-run files past the retention period."""
    import config

    config.check_required()
    init_db()
    interrupted = get_repository().mark_interrupted_runs()
    if interrupted:
        logger.warning("%d interrupted runs marked failed at startup", interrupted)
    removed = edge_files.cleanup_expired(_retention_days())
    if removed:
        logger.info("retention cleanup removed %d folders", len(removed))
    from datetime import datetime, timedelta, timezone

    from rag.doc_loader import PRINCIPAL_SCOPE

    cutoff = datetime.now(timezone.utc) - timedelta(days=_retention_days())
    chunks = get_repository().delete_chunks_before(cutoff, keep_scope=PRINCIPAL_SCOPE)
    if chunks:
        logger.info("retention cleanup removed %d document chunks", chunks)


if __name__ == "__main__":
    import config
    from edge.console import force_utf8

    force_utf8("stdout", "stderr")  # Windows: redirected output is cp1252 otherwise
    configure_logging()
    try:
        startup()
    except config.ConfigError as e:
        raise SystemExit(f"EDGE did not start: {e}") from None
    app.run(debug=False, port=5000, threaded=True)
