"""Shared offline fakes."""


class KeywordEmbeddings:
    """Deterministic fake embedder: one axis per keyword; text containing a
    keyword gets weight on that axis. Same interface as LangChain Embeddings."""

    KEYWORDS = ["alpha", "beta", "gamma", "delta", "epsilon", "zeta"]

    def _vec(self, text):
        v = [0.0] * 384
        t = str(text).lower()
        for i, k in enumerate(self.KEYWORDS):
            if k in t:
                v[i] = 1.0
        if not any(v):
            v[383] = 1.0
        return v

    def embed_query(self, text):
        return self._vec(text)

    def embed_documents(self, texts):
        return [self._vec(t) for t in texts]


def ai_error(code: int, quota: str | None = None, retry: str | None = None):
    """A real google-genai APIError as Gemini sends it: the status, and for a 429 the
    quota id and the retry time in `details`."""
    from google.genai.errors import APIError

    details = []
    if quota:
        details.append(
            {
                "@type": "type.googleapis.com/google.rpc.QuotaFailure",
                "violations": [{"quotaId": quota}],
            }
        )
    if retry:
        details.append({"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": retry})
    body = {"error": {"code": code, "message": "SECRET PROMPT TEXT", "details": details}}
    return APIError(code, body)


DAILY = "GenerateRequestsPerDayPerProjectPerModel-FreeTier"
PER_MINUTE = "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"


def stage(repo, tmp_path, name: str, text: str, side: str) -> str:
    """One staged text file, as POST /api/upload leaves it. Returns its upload id."""
    import uuid

    from edge.files import sha256_bytes

    folder = tmp_path / uuid.uuid4().hex
    folder.mkdir()
    (folder / name).write_text(text, encoding="utf-8")
    data = text.encode()
    return repo.create_upload(name, name, str(folder / name), len(data), sha256_bytes(data), side)


def set_created(repo, run_id: str, when) -> None:
    """Move a run's start; the repository itself never changes it."""
    from sqlalchemy import update

    from edge.db import Run

    with repo.engine.begin() as conn:
        conn.execute(update(Run).where(Run.id == run_id).values(created_at=when))
