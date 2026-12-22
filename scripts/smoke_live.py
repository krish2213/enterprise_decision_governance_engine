"""Live smoke test: run ONE principal/client pair through the full 7-agent pipeline.

This makes LIVE calls: Gemini (LLM quota, including the review's Advocate and
Skeptic) and Serper (one-time free credits). Run it by hand only; tests never run it.

    python scripts/smoke_live.py            # asks for confirmation
    python scripts/smoke_live.py --yes      # no prompt

Inputs default to the synthetic test documents in inputs/ (FlameX Foods is fictional;
the Burger King text is unverified test content, not real company data). Keys are read
from the environment / .env by the app itself and are never printed: the script prints
only whether each key is set. The run stops at the approval step; the CRM is off.

Prints, before the run: the LLM budget for the current quota day (with the next reset
in local time; EDGE's own count) and the requests-per-minute limit. After the run: final
status and score, base vs reviewed score, review findings accepted and rejected (with
reasons), the claim citation pass rate, LLM calls per stage, and Serper credits. The
confirmation question goes to stderr, so it stays visible when stdout is redirected. Exit code 0 = analysis finished (awaiting approval; nothing is pushed to the CRM), 1 = failed, 2 = not started, 130 = interrupted (Ctrl+C; the run is
marked failed).
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PRINCIPAL_DOC = ROOT / "inputs" / "flamexfoods_doc.txt"
DEFAULT_CLIENT_DOC = ROOT / "inputs" / "burger_king.txt"
KEY_NAMES = ("GEMINI_API_KEY", "SERPER_API_KEY")


def _redact(text) -> str:
    from edge.logging_setup import redact

    return redact(str(text))


# Display only (EDGE does not pace calls yet): the requests-per-minute limit AI Studio
# showed for gemini-3.5-flash-lite on this project, checked 2026-12-21.
RPM_LIMIT = 15
CONFIRM_PROMPT = "This makes live Gemini and Serper calls. Continue? [y/N] "


def _num(value) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def _local(dt: datetime, tz) -> str:
    local = dt.astimezone(tz)
    offset = local.strftime("%z")
    return f"{local:%Y-%m-%d %H:%M} local (UTC{offset[:3]}:{offset[3:]})"


def budget_lines(budget, tz=None) -> list[str]:
    """Quota lines printed before a run. tz: local time zone (default: this machine's)."""
    tz = tz or datetime.now().astimezone().tzinfo
    start, reset = budget.window()
    return [
        f"LLM budget:        {budget.remaining()} of {budget.config.daily_limit} calls left "
        "in the current quota day",
        f"  quota day:       {_local(start, tz)} to {_local(reset, tz)} "
        "(midnight to midnight Pacific); next reset " + _local(reset, tz),
        "  counted by:      EDGE, in this database only; calls made with the same key "
        "elsewhere (AI Studio, other scripts or databases) are not included",
        f"  rate limit:      {RPM_LIMIT} requests per minute (AI Studio, checked 2026-12-21); "
        "EDGE does not pace calls to it yet",
    ]


def confirm(stdin=None, stderr=None) -> bool:
    """Ask on stderr, so the question stays visible when stdout is redirected."""
    stdin, stderr = stdin or sys.stdin, stderr or sys.stderr
    print(CONFIRM_PROMPT, end="", file=stderr, flush=True)
    return stdin.readline().strip().lower() in ("y", "yes")


def _stage_lines(by_node: dict) -> list[str]:
    from edge.run_summary import calls_per_stage

    lines = []
    for row in calls_per_stage(by_node):
        parts = ", ".join(f"{n} {u}" for n, u in row["by_node"].items())
        lines.append(f"  - {row['stage']}: {row['calls']}" + (f" ({parts})" if parts else ""))
    return lines


def _review_lines(review: dict | None) -> list[str]:
    if not review:
        return ["review:            no review result recorded"]
    accepted, rejected = review.get("accepted") or [], review.get("rejected") or []
    moved = {a["dimension"]: a for a in review.get("adjustments") or []}
    contested = set(review.get("contested") or [])
    lines = [
        f"review:            {review.get('review_status')} (debate {review.get('debate')}); "
        f"{len(accepted)} finding(s) accepted, {len(rejected)} rejected"
    ]
    for f in accepted:
        dim = f["dimension"]
        if dim in moved:
            a = moved[dim]
            effect = f"{a['before']:.2f} -> {a['after']:.2f}"
        else:
            effect = "contested, unchanged" if dim in contested else "no change"
        cites = ", ".join(f.get("source_ids") or [])
        lines.append(f"  + {f['role']} {f['direction']} {dim}: {effect} (cites {cites})")
    for r in rejected:
        lines.append(f"  - {r['role']} {r.get('dimension') or '?'}: rejected, {r['reason']}")
    if review.get("review_error"):
        lines.append(f"  error: {review['review_error']}")
    return lines


def format_report(
    run: dict, usage: dict, evidence: dict | None, review: dict | None = None
) -> list[str]:
    """Lines to print after the run. Pure; never includes keys (values are redacted)."""
    review = review or {}
    gemini = usage.get("gemini", {})
    final = review.get("classification") or "n/a"
    lines = [
        f"run_id:            {run.get('run_id')}",
        f"status:            {run.get('status')} (stage: {run.get('current_stage')})",
        f"final:             {final}, score {_num(review.get('reviewed_score'))}",
        f"score:             base {_num(review.get('base_score'))} -> reviewed "
        f"{_num(review.get('reviewed_score'))}",
    ]
    lines += _review_lines(review or None)
    if evidence:
        total, verified = evidence.get("total", 0), evidence.get("verified", 0)
        rate_s = f"{verified / total:.0%}" if total else "n/a"
        lines.append(
            f"claims:            {verified} verified, {evidence.get('dropped', 0)} failed "
            f"verification (of {total}; citation pass rate {rate_s})"
        )
    else:
        lines.append("claims:            no evidence summary recorded (scoring did not finish)")
    lines.append(
        f"LLM calls (Gemini): {gemini.get('calls', 0)} used, "
        f"{gemini.get('cache_hits', 0)} cache hits; per stage:"
    )
    lines += _stage_lines(gemini.get("by_node", {}))
    for provider in sorted(set(usage) - {"gemini"}):
        p = usage[provider]
        lines.append(
            f"{provider}: {p.get('units', 0)} units in {p.get('calls', 0)} calls, "
            f"{p.get('cache_hits', 0)} cache hits"
        )
    if run.get("error_message"):
        lines.append(f"error:             {_redact(run['error_message'])[:500]}")
    return [_redact(line) for line in lines]


def preflight(repo, budget) -> list[str]:
    """Reasons not to start. Empty list = OK to start."""
    problems = []
    active = repo.active_run()
    if active:
        problems.append(f"another run is active ({active['run_id']}); wait for it to finish")
    refusal = budget.start_refusal()
    if refusal:
        problems.append(refusal)
    return problems


def execute_run(repo, run_id: str, runner) -> bool:
    """Run the pipeline. On Ctrl+C, mark the run failed (interrupted) so it does not
    stay 'running' and block the next run. Returns False if interrupted."""
    try:
        runner()
        return True
    except KeyboardInterrupt:
        repo.fail_run(run_id, "Interrupted: stopped with Ctrl+C during the run.", stage="failed")
        return False


def run(args) -> int:
    from dotenv import load_dotenv

    # The smoke run stops at the approval step; nothing is pushed to a CRM. CRM off also
    # means no Zoho settings are needed. Set before .env loads (load_dotenv won't override).
    os.environ["EDGE_CRM_MODE"] = "off"
    load_dotenv(ROOT / ".env")

    import config

    for name in KEY_NAMES:
        print(f"{name}: {'set' if os.getenv(name) else 'MISSING'}")
    try:
        config.check_required()
        model = config.gemini_model()
    except config.ConfigError as e:
        print(f"not started: {e}")
        return 2
    print(f"model: {model} | CRM: off | principal: {args.principal} | client: {args.client}")

    from edge import files as edge_files
    from edge.llm_budget import LlmBudget
    from edge.repository import get_repository, init_db

    init_db()
    repo = get_repository()
    budget = LlmBudget(repo, None)
    problems = preflight(repo, budget)
    if problems:
        for p in problems:
            print(f"not started: {p}")
        return 2
    for line in budget_lines(budget):
        print(line)

    if not args.yes and not confirm():
        print("not started: cancelled")
        return 2

    # Principal document: index only this file into the (shared) principal store.
    from rag.doc_loader import PRINCIPAL_SCOPE, embed_and_store_documents

    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(args.principal_doc, tmp)
        chunks = embed_and_store_documents(tmp, PRINCIPAL_SCOPE, repo=repo)
    print(f"principal doc indexed: {chunks} chunks (the principal store is shared and may")
    print("  also hold documents uploaded earlier through the UI)")

    # Client document: same path as POST /api/upload/client + POST /api/run.
    data = Path(args.client_doc).read_bytes()
    safe_name = edge_files.sanitize_filename(Path(args.client_doc).name)
    edge_files.validate_upload(data, safe_name)
    stored_name, path = edge_files.stage_upload(data, safe_name)
    upload_id = repo.create_upload(
        Path(args.client_doc).name, stored_name, path, len(data), edge_files.sha256_bytes(data)
    )
    run_id = repo.create_run(args.client, args.principal)
    uploads = repo.claim_uploads(run_id, [upload_id])
    print(f"run_id: {run_id} (running; this can take several minutes)")

    import api

    if not execute_run(
        repo, run_id, lambda: api._run_pipeline(run_id, args.client, args.principal, uploads)
    ):
        print(f"\ninterrupted: run {run_id} marked failed (interrupted)")
        return 130

    run_row = repo.get_run(run_id) or {"run_id": run_id, "status": "unknown"}
    print("\n=== smoke_live result ===")
    for line in format_report(
        run_row,
        repo.usage_summary(run_id),
        repo.get_state(run_id).get("evidence"),
        repo.get_artifact(run_id, "review"),
    ):
        print(line)
    print("Details: GET /api/runs/" + run_id + " (with the API running)")
    # The smoke run stops at the approval step; it never pushes to the CRM.
    return 0 if run_row.get("status") in ("awaiting_approval", "completed") else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--client", default="Burger King")
    parser.add_argument("--principal", default="FlameX Foods")
    parser.add_argument("--client-doc", default=str(DEFAULT_CLIENT_DOC))
    parser.add_argument("--principal-doc", default=str(DEFAULT_PRINCIPAL_DOC))
    parser.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from edge.console import force_utf8
    from edge.logging_setup import configure_logging

    force_utf8("stdout", "stderr")  # Windows: redirected output is cp1252 otherwise
    configure_logging()
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
