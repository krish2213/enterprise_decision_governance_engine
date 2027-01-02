import os
import sys

os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")  # Chroma (a CrewAI dependency) telemetry off

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest  # noqa: E402

# CI also runs the suite against Postgres: set EDGE_TEST_DATABASE_URL to an empty,
# disposable database (its public schema is dropped before every test that uses it).
PG_TEST_URL = os.getenv("EDGE_TEST_DATABASE_URL", "").strip()


def _reset_postgres(url: str) -> None:
    from sqlalchemy import create_engine, text

    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE"))
        conn.execute(text("CREATE SCHEMA public"))
    engine.dispose()


@pytest.fixture
def db_url(tmp_path):
    if PG_TEST_URL:
        _reset_postgres(PG_TEST_URL)
        return PG_TEST_URL
    return "sqlite:///" + str(tmp_path / "edge-test.db").replace("\\", "/")


@pytest.fixture
def repo(db_url):
    from edge.db import make_engine
    from edge.repository import SqlRunRepository, init_db

    init_db(db_url)
    r = SqlRunRepository(make_engine(db_url))
    yield r
    r.engine.dispose()


@pytest.fixture(scope="session", autouse=True)
def _isolated_default_database(tmp_path_factory):
    """Any code that opens the default repository during tests uses a temp DB."""
    from edge.repository import init_db

    url = "sqlite:///" + str(tmp_path_factory.mktemp("db") / "default.db").replace("\\", "/")
    old = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = url
    init_db(url)
    yield url
    if old is None:
        os.environ.pop("DATABASE_URL", None)
    else:
        os.environ["DATABASE_URL"] = old


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    """Unit tests must not reach live APIs: any non-loopback connect fails."""
    import socket

    real_connect = socket.socket.connect

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise RuntimeError(f"network access blocked in tests: {host}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)


@pytest.fixture(autouse=True)
def _no_live_groq(monkeypatch):
    """main.py and api.py load .env on import; a developer's Groq key must never make a
    unit test call Groq. Tests that need the cross-check set fake settings themselves."""
    for name in ("GROQ_API_KEY", "GROQ_API_KEY_2"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def _fresh_rate_limiter():
    """The Gemini per-minute window is shared by the whole process; each test starts empty."""
    from edge.llm_budget import reset_rate_limiter

    reset_rate_limiter()
    yield
    reset_rate_limiter()
