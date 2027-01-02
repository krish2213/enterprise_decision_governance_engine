"""Production entry point (waitress): startup runs first, PORT comes from the host."""

import config
from edge import serve


def test_starts_up_then_serves_on_the_host_port(monkeypatch):
    import api

    calls = []
    monkeypatch.setattr(api, "startup", lambda: calls.append("startup"))
    monkeypatch.setattr(api, "warm_up_in_background", lambda: calls.append("warm up"))
    monkeypatch.setenv("PORT", "10000")
    got = {}

    def fake_serve(app, **kw):
        calls.append("serve")
        got.update(kw, app=app)

    assert serve.main(serve=fake_serve) == 0
    assert calls == ["startup", "warm up", "serve"]
    assert got["app"] is api.app
    assert got["port"] == 10000 and got["host"] == "0.0.0.0" and got["threads"] == serve.THREADS


def test_missing_settings_stop_before_serving(monkeypatch, capsys):
    import api

    def bad():
        raise config.ConfigError("Missing required settings: GEMINI_API_KEY.")

    monkeypatch.setattr(api, "startup", bad)
    served = []
    assert serve.main(serve=lambda *a, **k: served.append(1)) == 2
    assert not served
    assert "EDGE did not start" in capsys.readouterr().err


def test_port_defaults_to_5000(monkeypatch):
    monkeypatch.delenv("PORT", raising=False)
    assert serve.port() == 5000


def test_render_blueprint_keeps_secrets_out_and_starts_the_server():
    from pathlib import Path

    import yaml

    spec = yaml.safe_load((Path(__file__).resolve().parent.parent / "render.yaml").read_text())
    (svc,) = spec["services"]
    assert svc["plan"] == "free"
    assert svc["startCommand"] == "python -m edge.serve"
    assert svc["healthCheckPath"] == "/healthz"
    env = {e["key"]: e for e in svc["envVars"]}
    for secret in ("GEMINI_API_KEY", "SERPER_API_KEY", "DATABASE_URL"):
        assert env[secret].get("sync") is False and "value" not in env[secret], secret
