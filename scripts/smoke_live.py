"""Live smoke test: run ONE principal/client pair through the full 7-agent pipeline.

This makes LIVE calls: Gemini (LLM quota), Serper (one-time free credits) and, for the
legacy review step, Groq. Run it by hand only; tests never run it.

    python scripts/smoke_live.py            # asks for confirmation
    python scripts/smoke_live.py --yes      # no prompt

Inputs default to the synthetic test documents in inputs/ (FlameX Foods is fictional;
the Burger King text is unverified test content, not real company data). Keys are read
from the environment / .env by the app itself and are never printed: the script prints
only whether each key is set. The CRM push is forced to the mock adapter.

Prints: run id, LLM calls used (by node), cache hits, Serper credits, claims verified /
failed, and the final run status. Exit code 0 = completed, 1 = failed, 2 = not started, 130 = interrupted (Ctrl+C; the run is
marked failed).
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PRINCIPAL_DOC = ROOT / "inputs" / "flamexfoods_doc.txt"
DEFAULT_CLIENT_DOC = ROOT / "inputs" / "burger_king.txt"
KEY_NAMES = ("GEMINI_API_KEY", "SERPER_API_KEY", "GROQ_API_KEY")


def _redact(text) -> str:
    from edge.logging_setup import redact

    return redact(str(text))


def format_report(run: dict, usage: dict, evidence: dict | None) -> list[str]:
    """Lines to print after the run. Pure; never includes keys (values are redacted)."""
    gemini = usage.get("gemini", {})
    lines = [
        f"run_id:            {run.get('run_id')}",
        f"status:            {run.get('status')} (stage: {run.get('current_stage')})",
        f"review_status:     {run.get('review_status')}",
        f"LLM calls (Gemini): {gemini.get('calls', 0)} used, "
        f"{gemini.get('cache_hits', 0)} cache hits",
    ]
    for node, units in sorted(gemini.get("by_node", {}).items()):
        lines.append(f"  - {node}: {units}")
    for provider in sorted(set(usage) - {"gemini"}):
        p = usage[provider]
        lines.append(
            f"{provider}: {p.get('units', 0)} units in {p.get('calls', 0)} calls, "
            f"{p.get('cache_hits', 0)} cache hits"
        )
    if evidence:
        rate = evidence.get("failure_rate")
        rate_s = f"{rate:.0%}" if isinstance(rate, (int, float)) else "n/a"
        lines.append(
            f"claims:            {evidence.get('verified', 0)} verified, "
            f"{evidence.get('dropped', 0)} failed verification "
            f"(of {evidence.get('total', 0)}; failure share {rate_s})"
        )
    else:
        lines.append("claims:            no evidence summary recorded (scoring did not finish)")
    if run.get("error_message"):
        lines.append(f"error:             {_redact(run['error_message'])[:500]}")
    return [_redact(line) for line in lines]


def preflight(repo, budget) -> list[str]:
    """Reasons not to start. Empty list = OK to start."""
    problems = []
    active = repo.active_run()
    if active:
        problems.append(f"another run is active ({active['run_id']}); wait for it to finish")
    if not budget.can_start_run():
        problems.append(
            f"daily LLM budget too low: {budget.used_today()} of {budget.config.daily_limit} "
            f"used today, need {budget.config.min_calls_per_run} plus margin "
            f"{budget.config.safety_margin}"
        )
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

    os.environ["EDGE_CRM_MODE"] = "mock"  # set before .env loads; load_dotenv won't override
    load_dotenv(ROOT / ".env")

    import config

    try:
        model = config.gemini_model()
    except config.ConfigError as e:
        print(f"not started: {e}")
        return 2
    for name in KEY_NAMES:
        print(f"{name}: {'set' if os.getenv(name) else 'MISSING'}")
    if not os.getenv("GEMINI_API_KEY"):
        print("not started: GEMINI_API_KEY is missing")
        return 2
    print(f"model: {model} | CRM: mock | principal: {args.principal} | client: {args.client}")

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
    print(f"LLM budget: {budget.remaining()} of {budget.config.daily_limit} calls left today")

    if not args.yes:
        answer = input("This makes live Gemini, Serper and Groq calls. Continue? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("not started: cancelled")
            return 2

    # Principal document: index only this file into the (shared) principal store.
    from rag.doc_loader import embed_and_store_documents
    from rag.doc_retriever import VECTOR_DIR as PRINCIPAL_VECTOR_DIR

    with tempfile.TemporaryDirectory() as tmp:
        shutil.copy(args.principal_doc, tmp)
        chunks = embed_and_store_documents(tmp, PRINCIPAL_VECTOR_DIR, "principal_company_docs")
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
        run_row, repo.usage_summary(run_id), repo.get_state(run_id).get("evidence")
    ):
        print(line)
    print("Details: GET /api/runs/" + run_id + " (with the API running)")
    return 0 if run_row.get("status") == "completed" else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--client", default="Burger King")
    parser.add_argument("--principal", default="FlameX Foods")
    parser.add_argument("--client-doc", default=str(DEFAULT_CLIENT_DOC))
    parser.add_argument("--principal-doc", default=str(DEFAULT_PRINCIPAL_DOC))
    parser.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    from edge.logging_setup import configure_logging

    configure_logging()
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
