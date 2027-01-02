"""Per-run file locations, upload staging and filename sanitising."""

from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import shutil
import time
from datetime import datetime, timezone

from werkzeug.utils import secure_filename

from edge.failures import FileUnreadable
from edge.repository import SIDES

logger = logging.getLogger("edge")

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


def max_upload_mb() -> float:
    return float(os.getenv("EDGE_MAX_UPLOAD_MB", "5"))


def max_upload_bytes() -> int:
    return int(max_upload_mb() * 1024 * 1024)


def uploads_enabled() -> bool:
    return os.getenv("EDGE_UPLOADS_ENABLED", "true").strip().lower() in ("1", "true", "yes")


NO_TEXT = "File has no readable text"


def _characters(text: str) -> int:
    return len(" ".join(text.split()))


def check_pdf(data: bytes) -> dict:
    """Parse the PDF now so a bad file fails at upload, not later in the run.
    Rejects unreadable, encrypted, page-less and text-less (e.g. scanned) PDFs. Returns
    {"pages", "characters"}: what was read. Raises ValueError with a message safe to
    show the user."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
        encrypted = reader.is_encrypted
        page_count = 0 if encrypted else len(reader.pages)
        text = "" if encrypted else " ".join(p.extract_text() or "" for p in reader.pages)
    except Exception as e:  # any parser error means the file is unusable
        raise ValueError(f"File is not a readable PDF ({type(e).__name__}).") from e
    if encrypted:
        raise ValueError("PDF is encrypted; upload an unencrypted copy.")
    if page_count == 0:
        raise ValueError("File is not a readable PDF (no pages).")
    if not text.strip():
        raise ValueError(
            f"{NO_TEXT}: no extractable text was found (scanned PDFs are not supported)."
        )
    return {"pages": page_count, "characters": _characters(text)}


def validate_upload(data: bytes, safe_name: str) -> dict:
    """Check size and that the content matches the extension, and that it has readable
    text. Returns {"pages", "characters"} (pages is None for a text file). Raises
    ValueError."""
    if not data:
        raise ValueError("File is empty.")
    if len(data) > max_upload_bytes():
        raise ValueError(f"File is larger than {max_upload_bytes() // (1024 * 1024)} MB.")
    ext = safe_name.rsplit(".", 1)[-1].lower()
    if ext == "pdf":
        if not data.startswith(b"%PDF-"):
            raise ValueError("File does not look like a PDF.")
        return check_pdf(data)
    if b"\x00" in data:
        raise ValueError("Text file contains binary data.")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as e:
        raise ValueError("Text file is not valid UTF-8.") from e
    if not text.strip():
        raise ValueError(f"{NO_TEXT}: the file holds only spaces or blank lines.")
    return {"pages": None, "characters": _characters(text)}


def _check_run_id(run_id: str) -> str:
    if not _RUN_ID.match(run_id or ""):
        raise ValueError("Invalid run id.")
    return run_id


def staging_dir() -> str:
    return os.path.join(data_root(), "uploads", "staging")


def run_docs_dir(run_id: str, side: str) -> str:
    """One side's folder of a run: company_docs or prospect_docs."""
    if side not in SIDES:
        raise ValueError(f"unknown side {side!r}")
    return os.path.join(data_root(), "runs", _check_run_id(run_id), f"{side}_docs")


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


def move_uploads_to_run(
    run_id: str, uploads: list[dict], side: str, keep: bool = False
) -> dict[str, str]:
    """Move (or with `keep`, copy) one side's claimed uploads into the run's own folder. Returns each upload's
    new path by id. Same-content files are stored once (no duplicate chunks). A file that
    is no longer on disk is an error, never skipped."""
    dest = run_docs_dir(run_id, side)
    os.makedirs(dest, exist_ok=True)
    stored: dict[str, str] = {}  # content hash -> path
    paths: dict[str, str] = {}
    for u in uploads:
        sha = u["content_sha256"]
        if sha not in stored:
            if not os.path.exists(u["path"]):
                raise FileUnreadable("An uploaded file is no longer on the server.")
            target = os.path.join(dest, u["stored_name"])
            if os.path.exists(target):
                stem, ext = u["stored_name"].rsplit(".", 1)
                target = os.path.join(dest, f"{stem}_{sha[:8]}.{ext}")
            if keep:
                shutil.copyfile(u["path"], target)
            else:
                shutil.move(u["path"], target)
                try:
                    os.rmdir(os.path.dirname(u["path"]))
                except OSError:
                    pass  # folder not empty; it is cleaned up by retention
            stored[sha] = target
        paths[u["upload_id"]] = stored[sha]
    return paths


def cleanup_expired(retention_days: float, now: float | None = None) -> list[str]:
    """Delete per-run folders and stale staging folders older than the retention
    period. Returns the removed paths. (Document chunks are in the database.)"""
    now = now or time.time()
    cutoff = now - retention_days * 86400
    removed = []
    for parent in (
        os.path.join(data_root(), "runs"),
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


def clean_up(repo, retention_days: float, now: float | None = None) -> None:
    """The retention pass, at startup and before each new analysis: files and folders,
    upload records (marked deleted, never removed) and document chunks, including the old
    chunks every analysis used to share. The embedding and search caches are kept. A
    failure is logged, and the next pass tries again."""
    now = now or time.time()
    before = datetime.fromtimestamp(now - retention_days * 86400, timezone.utc)
    for what, work in (
        ("files", lambda: len(cleanup_expired(retention_days, now))),
        ("upload records", lambda: repo.expire_uploads(before)),
        ("document chunks", lambda: repo.delete_chunks_before(before)),
    ):
        try:
            if removed := work():
                logger.info("retention: %d %s expired", removed, what)
        except Exception:
            logger.exception("retention of %s failed", what)
