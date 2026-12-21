"""Per-run file locations, upload staging and filename sanitising."""

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import time

from werkzeug.utils import secure_filename

ALLOWED_EXTENSIONS = {"pdf", "txt"}
_RUN_ID = re.compile(r"^[0-9a-f]{32}$")
_BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def data_root() -> str:
    return os.getenv("EDGE_DATA_DIR") or _BASE_DIR


def sanitize_filename(name: str, max_stem: int = 100) -> str:
    """Safe basename with an allowed extension, or ValueError."""
    base = secure_filename(os.path.basename((name or "").replace("\\", "/")))
    if "." not in base:
        raise ValueError("File name has no extension.")
    stem, ext = base.rsplit(".", 1)
    ext = ext.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"File type .{ext} is not allowed.")
    stem = stem.strip("._")[:max_stem] or "file"
    return f"{stem}.{ext}"


def max_upload_bytes() -> int:
    return int(float(os.getenv("EDGE_MAX_UPLOAD_MB", "5")) * 1024 * 1024)


def uploads_enabled() -> bool:
    return os.getenv("EDGE_UPLOADS_ENABLED", "true").strip().lower() in ("1", "true", "yes")


_PDF_TEXT_CHECK_PAGES = 20


def check_pdf(data: bytes) -> None:
    """Parse the PDF now so a bad file fails at upload, not later in the run.
    Rejects unreadable, encrypted, page-less and text-less (e.g. scanned) PDFs.
    Raises ValueError with a message safe to show the user."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        encrypted = reader.is_encrypted
        pages = [] if encrypted else reader.pages[:_PDF_TEXT_CHECK_PAGES]
        page_count = 0 if encrypted else len(reader.pages)
        has_text = any((page.extract_text() or "").strip() for page in pages)
    except Exception as e:  # any parser error means the file is unusable
        raise ValueError(f"File is not a readable PDF ({type(e).__name__}).") from e
    if encrypted:
        raise ValueError("PDF is encrypted; upload an unencrypted copy.")
    if page_count == 0:
        raise ValueError("File is not a readable PDF (no pages).")
    if not has_text:
        raise ValueError(
            "PDF has no extractable text in its first pages (scanned PDFs are not supported)."
        )


def validate_upload(data: bytes, safe_name: str) -> None:
    """Check size and that the content matches the extension. Raises ValueError."""
    if not data:
        raise ValueError("File is empty.")
    if len(data) > max_upload_bytes():
        raise ValueError(f"File is larger than {max_upload_bytes() // (1024 * 1024)} MB.")
    ext = safe_name.rsplit(".", 1)[-1].lower()
    if ext == "pdf":
        if not data.startswith(b"%PDF-"):
            raise ValueError("File does not look like a PDF.")
        check_pdf(data)
    if ext == "txt":
        if b"\x00" in data:
            raise ValueError("Text file contains binary data.")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as e:
            raise ValueError("Text file is not valid UTF-8.") from e


def _check_run_id(run_id: str) -> str:
    if not _RUN_ID.match(run_id or ""):
        raise ValueError("Invalid run id.")
    return run_id


def staging_dir() -> str:
    return os.path.join(data_root(), "uploads", "staging")


def run_docs_dir(run_id: str) -> str:
    return os.path.join(data_root(), "runs", _check_run_id(run_id), "client_docs")


def run_vector_dir(run_id: str) -> str:
    return os.path.join(data_root(), "rag", "vector_store", "runs", _check_run_id(run_id))


def client_collection_name(run_id: str) -> str:
    return f"client_{_check_run_id(run_id)}"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def stage_upload(data: bytes, original_name: str) -> tuple[str, str]:
    """Write an upload to a unique staging path. Returns (stored_name, path)."""
    safe = sanitize_filename(original_name)
    folder = os.path.join(staging_dir(), sha256_bytes(data)[:16] + "_" + str(time.time_ns()))
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, safe)
    with open(path, "wb") as f:
        f.write(data)
    return safe, path


def move_uploads_to_run(run_id: str, uploads: list[dict]) -> str:
    """Move claimed uploads into the run's own folder. Returns the folder.
    Same-content files are stored once (no duplicate chunks)."""
    dest = run_docs_dir(run_id)
    os.makedirs(dest, exist_ok=True)
    seen: set[str] = set()
    for u in uploads:
        if u["content_sha256"] in seen or not os.path.exists(u["path"]):
            continue
        seen.add(u["content_sha256"])
        target = os.path.join(dest, u["stored_name"])
        if os.path.exists(target):
            stem, ext = u["stored_name"].rsplit(".", 1)
            target = os.path.join(dest, f"{stem}_{u['content_sha256'][:8]}.{ext}")
        shutil.move(u["path"], target)
        try:
            os.rmdir(os.path.dirname(u["path"]))
        except OSError:
            pass  # folder not empty; it is cleaned up by retention
    return dest


def cleanup_expired(retention_days: float, now: float | None = None) -> list[str]:
    """Delete per-run folders, per-run vector stores and stale staging folders
    older than the retention period. Returns the removed paths."""
    now = now or time.time()
    cutoff = now - retention_days * 86400
    removed = []
    for parent in (
        os.path.join(data_root(), "runs"),
        os.path.join(data_root(), "rag", "vector_store", "runs"),
        staging_dir(),
    ):
        if not os.path.isdir(parent):
            continue
        for name in os.listdir(parent):
            path = os.path.join(parent, name)
            if os.path.isdir(path) and os.path.getmtime(path) < cutoff:
                shutil.rmtree(path)
                removed.append(path)
    return removed
