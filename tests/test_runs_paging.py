"""The runs list is paged on the server: no run is ever cut off by a fixed limit.

GET /api/runs pages prospects (search, filters, counts), GET /api/runs?by=run pages
single runs (the audit log), and GET /api/prospect-runs pages one prospect's runs (the
panel). Visitors see public samples and public totals only. Synthetic company names;
no network."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from edge import run_list
from edge.db import Run
from edge.outcome import MEANINGS, OUTCOMES
from tests.test_api_public import CODE, H, client  # noqa: F401

T0 = datetime(2026, 11, 1, tzinfo=timezone.utc)
LONG = "Synthetic " + "Very Long Company Name Holdings International " * 4 + "Limited"


def make(repo, org, minutes, status="completed", public=False, seller=""):
    rid = repo.create_run(org, seller)
    repo.update_run(rid, status=status)
    with repo.engine.begin() as c:
        c.execute(
            update(Run).where(Run.id == rid).values(created_at=T0 + timedelta(minutes=minutes))
        )
    if public:
        repo.set_public_sample(rid, True)
    return rid


def get(client, url, owner=True):  # noqa: F811
    r = client.get(url, headers=H if owner else {})
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def all_prospects(client, query="", owner=True, limit=7):  # noqa: F811
    """Page through every prospect; returns the names in order and the last body."""
    names, offset, body = [], 0, None
    while offset is not None:
        body = get(client, f"/api/runs?limit={limit}&offset={offset}{query}", owner)
        names += [p["name"] for p in body["prospects"] if not p["pinned"]]
        offset = body["next_offset"]
    return names, body


def all_runs_of(client, name, owner=True, limit=20):  # noqa: F811
    ids, offset = [], 0
    while offset is not None:
        body = get(client, f"/api/prospect-runs?name={name}&limit={limit}&offset={offset}", owner)
        ids += [r["run_id"] for r in body["runs"]]
        offset = body["next_offset"]
    return ids, body


# ── sizes: 0, 1, 8 and 120 runs ──


def test_no_runs(client):  # noqa: F811
    body = get(client, "/api/runs")
    assert body["runs"] == [] and body["prospects"] == []
    assert body["total"] == 0 and body["total_runs"] == 0 and body["next_offset"] is None
    assert body["counts"] == {"waiting": 0, "decided": 0, "all": 0}
    assert get(client, "/api/runs?by=run")["runs"] == []
    assert client.get("/api/prospect-runs?name=Nobody", headers=H).status_code == 404


def test_one_run_keeps_the_old_fields(client, repo):  # noqa: F811
    rid = make(repo, "Acme Synthetic", 0, status="awaiting_approval")
    body = get(client, "/api/runs")
    [row] = body["runs"]
    assert row["run_id"] == rid and row["org_name"] == "Acme Synthetic"
    for field in ("status", "created_at", "outcome", "evidence_strength", "public_sample"):
        assert field in row
    assert body["read_only"] is False
    assert body["prospects"] == [
        {"name": "Acme Synthetic", "for": None, "key": "acme synthetic\n", "run_count": 1,
         "latest_run_id": rid, "newer_run_id": None, "run_ids": [rid], "pinned": False}
    ]  # fmt: skip
    assert body["counts"] == {"waiting": 1, "decided": 0, "all": 1}


def test_eight_runs_one_page(client, repo):  # noqa: F811
    for i in range(8):
        make(repo, f"Company {i} Synthetic", i)
    body = get(client, "/api/runs")
    assert [p["name"] for p in body["prospects"]] == [
        f"Company {i} Synthetic" for i in range(7, -1, -1)
    ]
    assert body["total"] == 8 and body["next_offset"] is None


def test_120_runs_every_prospect_and_run_is_reachable(client, repo):  # noqa: F811
    made = {}
    for i in range(120):  # 40 companies, 3 runs each, interleaved in time
        org = f"Firm {i % 40:02d} Synthetic"
        made.setdefault(org, []).append(make(repo, org, i))
    names, body = all_prospects(client)
    assert sorted(names) == sorted(made) and len(names) == len(set(names)) == 40
    assert body["total"] == 40 and body["total_runs"] == 120
    first = get(client, "/api/runs")
    assert len(first["prospects"]) == 10 and first["next_offset"] == 10
    for org, ids in made.items():
        got, _ = all_runs_of(client, org)
        assert got == list(reversed(ids))  # newest first, none missing
    # the flat list (audit log) reaches all 120 as well
    seen, offset = [], 0
    while offset is not None:
        b = get(client, f"/api/runs?by=run&limit=50&offset={offset}")
        seen += [r["run_id"] for r in b["runs"]]
        offset = b["next_offset"]
    assert len(seen) == len(set(seen)) == 120 and b["total"] == 120


def test_one_prospect_with_30_runs(client, repo):  # noqa: F811
    ids = [make(repo, LONG, i) for i in range(30)]
    body = get(client, "/api/runs")
    [p] = body["prospects"]
    assert p["run_count"] == 30 and p["run_ids"] == [ids[-1]]  # only the latest
    assert [r["run_id"] for r in body["runs"]] == [ids[-1]]
    page1 = get(client, f"/api/prospect-runs?name={LONG}")
    assert page1["total"] == 30 and len(page1["runs"]) == 20 and page1["next_offset"] == 20
    assert page1["latest_run_id"] == ids[-1] and page1["name"] == LONG
    page2 = get(client, f"/api/prospect-runs?name={LONG}&offset=20")
    assert len(page2["runs"]) == 10 and page2["next_offset"] is None
    # the name is matched whatever its case or outer spaces
    assert get(client, f"/api/prospect-runs?name=%20{LONG.upper()}%20")["total"] == 30


# ── search and filters ──


@pytest.fixture
def mixed(repo):
    make(repo, "Alpha Waiting Synthetic", 1, status="awaiting_approval")
    make(repo, "Beta Decided Synthetic", 2, status="completed")
    make(repo, "Gamma Rejected Synthetic", 3, status="rejected")
    make(repo, "Delta Failed Synthetic", 4, status="failed")
    make(repo, "Epsilon Waiting Synthetic", 5, status="awaiting_approval")
    make(repo, "Zeta Running Synthetic", 6, status="running")
    make(repo, "Alpha Waiting Synthetic", 0, status="completed")  # an older run of Alpha


def test_filters_counts_and_the_pinned_running_prospect(client, mixed):  # noqa: F811
    body = get(client, "/api/runs?filter=waiting")
    assert body["counts"] == {"waiting": 2, "decided": 2, "all": 6}
    assert [(p["name"], p["pinned"]) for p in body["prospects"]] == [
        ("Zeta Running Synthetic", True),
        ("Epsilon Waiting Synthetic", False),
        ("Alpha Waiting Synthetic", False),
    ]
    assert body["total"] == 2  # the pinned one is not counted in "waiting"
    decided = get(client, "/api/runs?filter=decided")
    assert [p["name"] for p in decided["prospects"] if not p["pinned"]] == [
        "Gamma Rejected Synthetic",
        "Beta Decided Synthetic",
    ]
    every = get(client, "/api/runs?filter=all")
    names = [p["name"] for p in every["prospects"]]
    assert names[0] == "Zeta Running Synthetic" and "Delta Failed Synthetic" in names
    assert not any(p["pinned"] for p in every["prospects"])
    # pinned only on the first page
    assert all(
        not p["pinned"] for p in get(client, "/api/runs?filter=waiting&offset=1")["prospects"]
    )


def test_search_narrows_counts_and_pages(client, mixed):  # noqa: F811
    body = get(client, "/api/runs?q=alpha")
    assert [p["name"] for p in body["prospects"]] == ["Alpha Waiting Synthetic"]
    assert body["counts"] == {"waiting": 1, "decided": 0, "all": 1}
    assert body["prospects"][0]["run_count"] == 2
    assert get(client, "/api/runs?q=ALPHA%20waiting")["total"] == 1
    assert get(client, "/api/runs?q=nothing-like-this")["total"] == 0
    flat = get(client, "/api/runs?by=run&q=alpha")
    assert flat["total"] == 2 and {r["org_name"] for r in flat["runs"]} == {
        "Alpha Waiting Synthetic"
    }
    # a running prospect that does not match the search is not pinned
    assert all(
        p["name"] != "Zeta Running Synthetic"
        for p in get(client, "/api/runs?q=beta&filter=waiting")["prospects"]
    )


def test_bad_filter_and_page_values(client, mixed):  # noqa: F811
    assert client.get("/api/runs?filter=everything", headers=H).status_code == 400
    body = get(client, "/api/runs?limit=abc&offset=-5")
    assert body["limit"] == run_list.PROSPECT_PAGE and body["offset"] == 0
    assert get(client, "/api/runs?limit=100000")["limit"] == run_list.MAX_PAGE


# ── visitors: public samples and public totals only ──


def test_visitors_see_public_runs_and_public_totals(client, repo):  # noqa: F811
    for i in range(5):
        make(repo, "Open Synthetic", i, public=i in (1, 3))
    make(repo, "Secret Synthetic", 9)
    body = get(client, "/api/runs", owner=False)
    assert body["read_only"] is True
    assert [p["name"] for p in body["prospects"]] == ["Open Synthetic"]
    assert body["prospects"][0]["run_count"] == 2 and body["total_runs"] == 2
    assert body["counts"]["all"] == 1
    assert all(r["public_sample"] for r in body["runs"])
    ids, panel = all_runs_of(client, "Open Synthetic", owner=False)
    assert panel["total"] == 2 and len(ids) == 2
    # a prospect with no public run answers like a missing one
    assert client.get("/api/prospect-runs?name=Secret%20Synthetic").status_code == 404
    assert (
        client.get("/api/prospect-runs?name=Nobody").get_json()
        == client.get("/api/prospect-runs?name=Secret%20Synthetic").get_json()
    )
    assert "Secret" not in str(get(client, "/api/runs?by=run", owner=False))
    # the owner sees everything
    assert get(client, "/api/runs")["total_runs"] == 6


def test_wrong_code_is_a_visitor(client, repo):  # noqa: F811
    make(repo, "Secret Synthetic", 0)
    r = client.get("/api/runs", headers={"X-Edge-Access": "wrong-code-xyz"})
    assert r.get_json()["total_runs"] == 0 and r.get_json()["read_only"] is True
    assert CODE  # the right code is set: the wrong one is simply not the owner


# ── the pure paging helpers ──


def heads_of(*rows):
    """Heads from (prospect, seller, status), newest first; the ids are a, b, c..."""
    return [
        {"run_id": "abcdef"[i], "org_name": o, "principal_name": s, "status": st}
        for i, (o, s, st) in enumerate(rows)
    ]


@pytest.mark.parametrize(
    "a, b, same",
    [
        (("Acme", "Shop"), ("Acme", "Shop"), True),
        (("ACME ", "shop"), (" acme", "SHOP  "), True),
        (("Acme  Foods", "My Shop"), ("Acme Foods", "My   Shop"), True),
        (("Acme", "Shop"), ("Acme", "Other"), False),  # two sellers never mix
        (("Acme", ""), ("Acme", None), True),  # no seller saved
        (("Acme", ""), ("Acme", "Shop"), False),
        (("Acme", "Shop"), ("Acme Ltd", "Shop"), False),  # another spelling
    ],
)
def test_one_prospect_per_name_and_seller(a, b, same):
    groups = run_list.group(heads_of((*a, "completed"), (*b, "completed")))
    assert len(groups) == (1 if same else 2)
    assert sum(g["run_count"] for g in groups) == 2


@pytest.mark.parametrize(
    "statuses, latest, newer, kind, count",
    [
        (["awaiting_approval", "completed"], "a", None, "waiting", 2),
        (["running", "awaiting_approval"], "b", "a", "waiting", 2),
        (["failed", "rejected"], "b", "a", "decided", 2),
        (["queued", "failed", "approved"], "c", "a", "decided", 3),
        (["completed", "failed"], "a", None, "decided", 2),
        (["stopped", "completed"], "b", None, "decided", 1),
        (["stopped", "failed", "awaiting_approval"], "c", "b", "waiting", 2),
        (["failed"], None, "a", "none", 1),
        (["running"], None, "a", "none", 1),
    ],
)
def test_latest_is_the_newest_finished_analysis(statuses, latest, newer, kind, count):
    [g] = run_list.group(heads_of(*[("Acme", "Shop", s) for s in statuses]))
    assert (g["latest"] or {}).get("run_id") == latest
    assert (g["newer"] or {}).get("run_id") == newer
    assert g["kind"] == kind and g["run_count"] == count


def test_a_prospect_with_only_stopped_analyses_is_not_listed(client, repo):  # noqa: F811
    rid = make(repo, "Acme", 0, "stopped", seller="Shop")
    assert get(client, "/api/runs")["counts"] == {"waiting": 0, "decided": 0, "all": 0}
    assert client.get("/api/prospect-runs?name=Acme&for=Shop", headers=H).status_code == 404
    assert [r["run_id"] for r in get(client, "/api/runs?by=run")["runs"]] == [rid]  # audit log


def test_two_sellers_are_two_prospects_everywhere(client, repo):  # noqa: F811
    a = make(repo, "Acme", 0, "awaiting_approval", seller="North Shop")
    b = make(repo, "ACME", 1, "completed", seller="South Shop")
    newer = make(repo, "Acme", 2, "running", seller="north  shop")
    body = get(client, "/api/runs")
    assert body["counts"] == {"waiting": 1, "decided": 1, "all": 2}
    assert [(p["for"], p["latest_run_id"], p["newer_run_id"]) for p in body["prospects"]] == [
        ("North Shop", a, newer),
        ("South Shop", b, None),
    ]
    assert [p["for"] for p in get(client, "/api/runs?q=south")["prospects"]] == ["South Shop"]
    # a waiting prospect with a newer running analysis is listed once, and not pinned
    [w] = get(client, "/api/runs?filter=waiting")["prospects"]
    assert w["latest_run_id"] == a and w["pinned"] is False
    panel = get(client, "/api/prospect-runs?name=acme&for=NORTH%20shop")
    assert panel["total"] == 2 and panel["latest_run_id"] == a and panel["for"] == "North Shop"
    assert client.get("/api/prospect-runs?name=Acme", headers=H).status_code == 404


def test_the_panel_sorts_across_pages(client, repo):  # noqa: F811
    ids = [make(repo, "Acme", i, seller="Shop") for i in range(45)]
    for order, want in (("newest", ids[::-1]), ("oldest", ids)):
        got, offset = [], 0
        while offset is not None:
            body = get(
                client, f"/api/prospect-runs?name=Acme&for=Shop&order={order}&offset={offset}"
            )
            assert body["total"] == 45 and body["latest_run_id"] == ids[-1]
            got += [r["run_id"] for r in body["runs"]]
            offset = body["next_offset"]
        assert got == want
    bad = client.get("/api/prospect-runs?name=Acme&for=Shop&order=up", headers=H)
    assert bad.status_code == 400


def test_a_row_says_what_its_outcome_means_and_what_zoho_did(client, repo):  # noqa: F811
    assert set(MEANINGS) == set(OUTCOMES)
    rid = make(repo, "Acme", 0)
    pipeline = {"outcome": {"outcome": "Monitor"}, "crm": {"status": "success"}}
    repo.save_artifact(rid, "pipeline", pipeline)
    [row] = get(client, "/api/runs")["runs"]
    assert row["outcome_meaning"] == "Good fit, better timing to come"
    assert row["words"]["decision"]["title"] == "Awaiting decision"
    repo.record_decision(rid, "approve", "Priya", "", None, "Monitor")
    repo.save_artifact(rid, "zoho", {"status": "success", "action": "updated"})
    assert get(client, "/api/runs")["runs"][0]["words"]["zoho"] == {
        "title": "Lead updated", "line": "Acme was already in Zoho"}  # fmt: skip


@pytest.mark.parametrize(
    "env, models",
    [
        ({}, ["Google Gemini"]),
        ({"GROQ_API_KEY": "k"}, ["Google Gemini"]),  # no model: the cross-check is off
        (
            {"GROQ_API_KEY": "k", "GROQ_MODEL": "openai/gpt-oss-120b"},
            ["Google Gemini", "OpenAI GPT-OSS"],
        ),
    ],
)
def test_settings(client, monkeypatch, env, models):  # noqa: F811
    for name in ("GROQ_API_KEY", "GROQ_MODEL", "EDGE_MAX_UPLOAD_MB"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("EDGE_RETENTION_DAYS", "3")
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    assert get(client, "/api/settings") == {
        "upload_mb": 5, "retention_days": 3, "models": models,
    }  # fmt: skip


def test_default_filter_is_waiting_only_when_any_wait(client, repo):  # noqa: F811
    for i in range(5):
        make(repo, f"Decided {i} Synthetic", i, status="completed")
    assert get(client, "/api/runs?filter=default")["filter"] == "all"
    make(repo, "Alpha Waiting Synthetic", 9, status="awaiting_approval")
    body = get(client, "/api/runs?filter=default")
    assert body["filter"] == "waiting"
    assert [p["name"] for p in body["prospects"]] == ["Alpha Waiting Synthetic"]
    # overall counts ignore the search; counts follow it
    body = get(client, "/api/runs?filter=default&q=decided%201")
    assert body["filter"] == "all" and body["counts"]["all"] == 1
    assert body["overall"] == {"waiting": 1, "decided": 5, "all": 6}


def test_default_is_all_when_the_page_shows_no_filters(client, repo):  # noqa: F811
    make(repo, "Beta Decided Synthetic", 0, status="completed")
    make(repo, "Alpha Waiting Synthetic", 1, status="awaiting_approval")
    body = get(client, "/api/runs?filter=default")  # 2 prospects: no filter controls
    assert body["filter"] == "all" and len(body["prospects"]) == 2
