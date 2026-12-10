import os
import sys

# Unit tests never reach the network: force Hugging Face offline mode.
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("ANONYMIZED_TELEMETRY", "False")  # Chroma telemetry off

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest  # noqa: E402


@pytest.fixture
def db_url(tmp_path):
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
