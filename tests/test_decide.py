"""Decide and Finished (owner, 2027-01-02, decision 0023): what each decision leads to, the
length of a reason, one decision only, and what the Finished page is given. Fakes only."""

import threading

import pytest

from edge import graph
from edge.decision_words import SYNCED, reason_problem
from edge.outcome import MEANINGS, OUTCOMES
from tests.test_api_public import CODE
from tests.test_graph import Fakes


@pytest.fixture
def start(repo, db_url, monkeypatch):
    """start(recommends, sync) -> (client, run id) of an analysis waiting for a decision."""
    import api

    monkeypatch.setenv("EDGE_ACCESS_CODE", CODE)
    api.app.config["EDGE_REPO"] = repo

    def go(recommends="Qualify Further", sync=True):
        wf = graph.Workflow(
            repo,
            graph.make_checkpointer(db_url),
            analyse=Fakes(repo, recommends=recommends).analyse,
            crm_login=sync,
        )
        monkeypatch.setattr(api, "_workflow", lambda: wf)
        monkeypatch.setenv("EDGE_CRM_MODE", "zoho" if sync else "off")
        run_id = repo.create_run("Acme", "P")
        wf.start(run_id, "Acme", "P")
        client = api.app.test_client()
        client.environ_base.update(HTTP_X_EDGE_ACCESS=CODE)
        return client, run_id

    yield go
    api.app.config.pop("EDGE_REPO", None)
    graph.reset_checkpointers()


def _decide(client, run_id, recommended, final, reason="Made-up reason"):
    body = {"actor": "Priya", "reason": reason}
    if final == "reject":
        return client.post(f"/api/runs/{run_id}/reject", json=body)
    if final != recommended:
        body |= {"override_outcome": final, "override_reason": reason}
    return client.post(f"/api/runs/{run_id}/approve", json=body)


def _rows(finished):
    return {r["label"]: r["text"] for r in finished["rows"]}


@pytest.mark.parametrize("sync", [True, False])
@pytest.mark.parametrize("final", [*OUTCOMES, "reject"])
@pytest.mark.parametrize("recommended", OUTCOMES)
def test_where_every_decision_leads(start, repo, recommended, final, sync):
    client, run_id = start(recommended, sync)
    run = _decide(client, run_id, recommended, final).get_json()["run"]
    assert run == client.get(f"/api/runs/{run_id}").get_json()
    connect = client.post(f"/api/runs/{run_id}/crm/connect").status_code
    if final in SYNCED and sync:
        assert run["status"] == "approved" and run["finished"] is None and connect != 409
        assert run["lead"]["fields"]["Lead_Status"] == {
            "Pursue": "Pre-Qualified", "Qualify Further": "Not Contacted"}[final]  # fmt: skip
        assert run["lead"]["fields"]["Description"].startswith(f"Outcome: {final.capitalize()}")
        return
    # Nothing else can reach Zoho, whatever the page asks for.
    assert run["lead"] is None and connect == 409
    f = run["finished"]
    assert f["sent"] is False and _rows(f)["{edge} recommended"] == recommended.capitalize()
    if final == "reject":
        assert run["status"] == "rejected" and f["title"] == "Acme won\u2019t be pursued"
        assert f["state"] == "Not proceeded" and _rows(f)["Final decision"] == "Rejected"
        return
    assert run["status"] == "completed"
    assert f["title"] == f"Final decision: {final.capitalize()}"
    assert f["state"] == ("Not synced" if final in SYNCED else "Not proceeded")
    assert repo.list_audit(run_id)[-1]["event"] == "crm_skipped"


@pytest.mark.parametrize(
    "text, problem",
    [
        (None, None),
        (" ".join(["word"] * 50), None),
        (" ".join(["word"] * 51), "50 words"),
        ("x" * 400, None),
        ("x" * 401, "400 characters"),
    ],
)
def test_the_length_of_a_reason(start, text, problem):
    assert (reason_problem(text) is None) == (problem is None)
    client, run_id = start()
    if text:
        r = _decide(client, run_id, "Qualify Further", "reject", text)
        assert r.status_code == (400 if problem else 200)
        assert not problem or problem in r.get_json()["error"]


def test_an_older_longer_reason_still_shows_in_full(start, repo):
    client, run_id = start()
    _decide(client, run_id, "Qualify Further", "reject")
    from edge.finished import view

    long = " ".join(["word"] * 90)
    decision = repo.get_decision(run_id) | {"reason": long}
    words = {"decision": {"title": "Rejected"}, "zoho": {"title": "Not proceeded"}}
    assert long in str(view(repo.get_run(run_id), decision, {}, words, None)["rows"])


def test_a_reason_is_left_out_when_none_was_given(start):
    client, run_id = start(sync=False)
    run = _decide(client, run_id, "Qualify Further", "Qualify Further", "").get_json()["run"]
    assert "Reason given" not in _rows(run["finished"])


def test_two_tabs_decide_once(start, repo):
    client, run_id = start(sync=False)
    answers, gate = [], threading.Barrier(2)

    def tab(final):
        import api

        c = api.app.test_client()
        c.environ_base.update(HTTP_X_EDGE_ACCESS=CODE)
        gate.wait()
        answers.append(_decide(c, run_id, "Qualify Further", final))

    tabs = [threading.Thread(target=tab, args=(x,)) for x in ("reject", "Monitor")]
    [t.start() for t in tabs]
    [t.join() for t in tabs]
    assert sorted(a.status_code for a in answers) == [200, 409]
    events = [e["event"] for e in repo.list_audit(run_id)]
    assert sum(e in ("approved", "rejected") for e in events) == 1
    # A later try gets what was decided, to show it instead of an error.
    late = _decide(client, run_id, "Qualify Further", "Pursue")
    assert late.status_code == 409 and late.get_json()["run"]["finished"]["title"]


def test_what_may_be_chosen_comes_with_its_meaning(start):
    client, run_id = start()
    rules = client.get(f"/api/runs/{run_id}").get_json()["deciding"]
    assert {c["outcome"]: c["meaning"] for c in rules["choices"]} == MEANINGS
    assert [c["outcome"] for c in rules["choices"] if c["synced"]] == list(SYNCED)
    assert (rules["reason_words"], rules["reason_chars"]) == (50, 400)


def test_visitors_get_no_names_reasons_or_drafts(start, repo):
    client, run_id = start(sync=False)
    repo.save_artifact(run_id, "outreach", {"decision_makers": [{"emails": [{"subject": "x"}]}]})
    signed_in = _decide(client, run_id, "Qualify Further", "Qualify Further").get_json()["run"]
    assert signed_in["finished"]["drafts"] is True
    repo.set_public_sample(run_id, True)
    import api

    f = api.app.test_client().get(f"/api/runs/{run_id}").get_json()["finished"]
    assert f["drafts"] is False and set(_rows(f)) == {"{edge} recommended", "Decided on"}


def test_a_decision_cut_off_by_a_restart_is_finished_at_the_next_start(start, repo):
    import api

    client, run_id = start()
    repo.record_decision(run_id, "reject", "Priya", "Too small")
    wf = api._workflow()
    assert repo.get_run(run_id)["status"] == "awaiting_approval"
    assert wf.settle() == 1 and repo.get_run(run_id)["status"] == "rejected"
    assert wf.settle() == 0


def test_an_outcome_approved_before_this_rule_never_reaches_zoho(start, repo):
    import api

    client, run_id = start("Monitor")
    wf = api._workflow()
    wf.syncs = lambda _run_id: True  # as it was before
    _decide(client, run_id, "Monitor", "Monitor")
    assert repo.get_run(run_id)["status"] == "approved"
    del wf.syncs
    assert client.post(f"/api/runs/{run_id}/crm/connect").status_code == 409
    assert client.get(f"/api/runs/{run_id}/crm/preview").status_code == 409
    assert wf.settle() == 1 and repo.get_run(run_id)["status"] == "completed"


def test_a_decision_needs_the_access_code(start):
    import api

    _, run_id = start()
    r = api.app.test_client().post(f"/api/runs/{run_id}/reject", json={})
    assert r.status_code in (401, 403)
