"""B2B Compatibility Engine — Flask API"""

import json
import os
import sys
import threading
from datetime import datetime, timezone

from dotenv import load_dotenv
from flask import Flask, jsonify, request, send_file
from flask_cors import CORS
from werkzeug.utils import secure_filename

load_dotenv()

app = Flask(__name__)
CORS(app)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
PRINCIPAL_DOCS_DIR = os.path.join(DATA_DIR, "principal_company_docs")
CLIENT_DOCS_DIR = os.path.join(DATA_DIR, "target_client_docs")
RAG_DIR = os.path.join(BASE_DIR, "rag")
ALLOWED_EXTENSIONS = {"pdf", "txt"}

if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)
if RAG_DIR not in sys.path:
    sys.path.insert(0, RAG_DIR)


def _prewarm_embeddings():
    try:
        from langchain_huggingface.embeddings import HuggingFaceEmbeddings

        HuggingFaceEmbeddings(model_name="all-MiniLM-L6-v2")
        print("[api] Embedding model pre-warmed.")
    except Exception as e:
        print(f"[api] Pre-warm warning (non-fatal): {e}")


_prewarm_embeddings()

_pipeline_state: dict = {
    "running": False,
    "org_name": None,
    "started_at": None,
    "current_stage": None,
    "error": None,
}


def allowed_file(f):
    return "." in f and f.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


def _read_json(path):
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def _read_steps(org_name):
    steps, path = [], os.path.join(BASE_DIR, f"steps_{org_name}.jsonl")
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    s = line.strip()
                    if s:
                        try:
                            steps.append(json.loads(s))
                        except Exception:
                            pass
    except Exception:
        pass
    return steps


@app.route("/api/upload/principal", methods=["POST"])
def upload_principal():
    if "file" not in request.files:
        return jsonify({"success": False, "error": "No file provided"}), 400
    file = request.files["file"]
    if not file.filename or not allowed_file(file.filename):
        return jsonify({"success": False, "error": "Invalid file. Only PDF or TXT accepted."}), 400
    os.makedirs(PRINCIPAL_DOCS_DIR, exist_ok=True)
    filename = secure_filename(file.filename)
    filepath = os.path.join(PRINCIPAL_DOCS_DIR, filename)
    file.save(filepath)
    try:
        from doc_loader import embed_and_store_documents

        embed_and_store_documents(
            PRINCIPAL_DOCS_DIR,
            os.path.join(RAG_DIR, "vector_store", "principal_company"),
            "principal_company_docs",
        )
        return jsonify(
            {
                "success": True,
                "filename": filename,
                "message": f'"{filename}" uploaded and indexed successfully.',
            }
        )
    except Exception as e:
        if os.path.exists(filepath):
            os.remove(filepath)
        return jsonify({"success": False, "error": f"Indexing failed: {e}"}), 500


@app.route("/api/upload/client", methods=["POST"])
def upload_client():
    if "file" not in request.files:
        return jsonify({"success": True, "skipped": True, "message": "No file — skipped."})
    file = request.files["file"]
    if not file.filename or not allowed_file(file.filename):
        return jsonify({"success": False, "error": "Invalid file."}), 400
    os.makedirs(CLIENT_DOCS_DIR, exist_ok=True)
    filename = secure_filename(file.filename)
    filepath = os.path.join(CLIENT_DOCS_DIR, filename)
    file.save(filepath)
    try:
        from doc_loader import embed_and_store_documents

        embed_and_store_documents(
            CLIENT_DOCS_DIR,
            os.path.join(RAG_DIR, "vector_store", "target_client"),
            "target_client_docs",
        )
    except Exception as e:
        print(f"[api] Client doc indexing warning: {e}")
    return jsonify({"success": True, "filename": filename, "message": f'"{filename}" uploaded.'})


def _run_pipeline(org_name: str, principal_company_name: str = ""):
    global _pipeline_state
    try:
        _pipeline_state["running"] = True
        _pipeline_state["current_stage"] = "initializing"
        _pipeline_state["error"] = None
        for prefix in ["pipeline_", "report_", "state_", "zoho_", "partial_report_", "toollog_"]:
            p = os.path.join(BASE_DIR, f"{prefix}{org_name}.json")
            if os.path.exists(p):
                os.remove(p)
        # toollog uses .jsonl — clean it separately
        toollog_path = os.path.join(BASE_DIR, f"toollog_{org_name}.jsonl")
        if os.path.exists(toollog_path):
            os.remove(toollog_path)
        steps_path = os.path.join(BASE_DIR, f"steps_{org_name}.jsonl")
        if os.path.exists(steps_path):
            os.remove(steps_path)
        from main import main as run_main

        result = run_main(org_name, principal_company_name)
        if isinstance(result, dict) and result.get("status") == "partial":
            _pipeline_state["error"] = result.get("error_message", "Pipeline terminated early.")
            _pipeline_state["current_stage"] = "failed"
        else:
            _pipeline_state["current_stage"] = "complete"
    except Exception as e:
        _pipeline_state["error"] = str(e)
        _pipeline_state["current_stage"] = "failed"
        print(f"[api] Pipeline error for '{org_name}': {e}")
    finally:
        _pipeline_state["running"] = False


@app.route("/api/run", methods=["POST"])
def run_pipeline():
    global _pipeline_state
    data = request.get_json() or {}
    org_name = data.get("org_name", "").strip()
    principal_company_name = data.get("principal_company_name", "").strip()
    if not org_name:
        return jsonify({"success": False, "error": "org_name is required."}), 400
    if _pipeline_state.get("running"):
        return jsonify(
            {
                "success": False,
                "error": f"Pipeline already running for '{_pipeline_state.get('org_name')}'.",
            }
        ), 409
    _pipeline_state = {
        "running": True,
        "org_name": org_name,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "current_stage": "initializing",
        "error": None,
    }
    threading.Thread(
        target=_run_pipeline, args=(org_name, principal_company_name), daemon=True
    ).start()
    return jsonify({"success": True, "org_name": org_name})


@app.route("/api/status/<path:org_name>", methods=["GET"])
def get_status(org_name):
    state_data = _read_json(os.path.join(BASE_DIR, f"state_{org_name}.json"))
    pipeline_data = _read_json(os.path.join(BASE_DIR, f"pipeline_{org_name}.json"))
    partial_data = _read_json(os.path.join(BASE_DIR, f"partial_report_{org_name}.json"))
    steps = _read_steps(org_name)
    errors, recovered_errors = [], []
    try:
        all_errors = _read_json(os.path.join(BASE_DIR, "error_log.json"))
        if isinstance(all_errors, list):
            org_errors = [e for e in all_errors if e.get("context", {}).get("org_name") == org_name]
            errors = [e for e in org_errors if not e.get("resolved", False)][-10:]
            recovered_errors = [e for e in org_errors if e.get("resolved", False)]
    except Exception:
        pass
    is_complete = bool(pipeline_data) and pipeline_data.get("status") == "success"
    is_failed = (
        bool(partial_data) or _pipeline_state.get("current_stage") == "failed"
    ) and not is_complete
    return jsonify(
        {
            "running": _pipeline_state.get("running", False),
            "current_stage": _pipeline_state.get("current_stage"),
            "started_at": _pipeline_state.get("started_at"),
            "current_agent": state_data.get("current_agent"),
            "timeline": state_data.get("timeline", []),
            "steps": steps,
            "is_complete": is_complete,
            "is_failed": is_failed,
            "pipeline_output": pipeline_data if is_complete else None,
            "partial_output": partial_data if is_failed else None,
            "errors": errors,
            "recovered_errors": recovered_errors,
            "has_recovery": len(recovered_errors) > 0 and is_complete,
            "error_message": _pipeline_state.get("error"),
        }
    )


@app.route("/api/download/<path:filename>", methods=["GET"])
def download_file(filename):
    if not (filename.endswith(".json") or filename.endswith(".jsonl")):
        return jsonify({"error": "Only .json/.jsonl files can be downloaded."}), 403
    filepath = os.path.join(BASE_DIR, filename)
    if not os.path.abspath(filepath).startswith(os.path.abspath(BASE_DIR)):
        return jsonify({"error": "Access denied."}), 403
    if not os.path.exists(filepath):
        return jsonify({"error": f"File '{filename}' not found."}), 404
    return send_file(filepath, as_attachment=True, download_name=filename)


@app.route("/api/check/principal", methods=["GET"])
def check_principal():
    vector_dir = os.path.join(RAG_DIR, "vector_store", "principal_company")
    has_docs = bool(
        os.path.exists(PRINCIPAL_DOCS_DIR)
        and [f for f in os.listdir(PRINCIPAL_DOCS_DIR) if f.lower().endswith((".pdf", ".txt"))]
    )
    has_vectors = os.path.exists(vector_dir) and bool(os.listdir(vector_dir))
    return jsonify(
        {"ready": has_docs and has_vectors, "has_docs": has_docs, "has_vectors": has_vectors}
    )


@app.route("/api/outreach/<path:org_name>", methods=["GET"])
def get_outreach(org_name):
    """Return the outreach JSON for a given org if it exists."""
    path = os.path.join(BASE_DIR, f"outreach_{org_name}.json")
    if not os.path.exists(path):
        return jsonify({"error": f"No outreach file found for '{org_name}'."}), 404
    data = _read_json(path)
    return jsonify(data)


@app.route("/api/health", methods=["GET"])
def health():
    return jsonify(
        {
            "status": "ok",
            "pipeline_running": _pipeline_state.get("running", False),
            "current_org": _pipeline_state.get("org_name"),
        }
    )


if __name__ == "__main__":
    print(f"[api] BASE_DIR: {BASE_DIR}")
    app.run(debug=False, port=5000, threaded=True)
