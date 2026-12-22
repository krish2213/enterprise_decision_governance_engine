"""Peak memory of a run, recorded on the server (Phase E1: Render's 512 MB limit)."""

from edge import resources


def test_reads_cgroup_peak_and_current(tmp_path):
    (tmp_path / "memory.peak").write_text("314572800\n")  # 300 MB
    (tmp_path / "memory.current").write_text("209715200\n")  # 200 MB
    out = resources.memory_snapshot(cgroup_dir=tmp_path, rusage=None)
    assert out["container_peak_mb"] == 300.0
    assert out["container_current_mb"] == 200.0


def test_missing_cgroup_files_are_reported_as_none(tmp_path):
    out = resources.memory_snapshot(cgroup_dir=tmp_path / "absent", rusage=None)
    assert out["container_peak_mb"] is None and out["container_current_mb"] is None


def test_unlimited_or_garbage_values_are_none(tmp_path):
    (tmp_path / "memory.peak").write_text("max\n")
    (tmp_path / "memory.current").write_text("")
    out = resources.memory_snapshot(cgroup_dir=tmp_path, rusage=None)
    assert out["container_peak_mb"] is None and out["container_current_mb"] is None


def test_process_peaks_from_rusage_in_kilobytes(tmp_path):
    class Usage:
        def __init__(self, kb):
            self.ru_maxrss = kb

    def rusage(who):
        return Usage(204800 if who == "self" else 102400)

    out = resources.memory_snapshot(cgroup_dir=tmp_path, rusage=rusage)
    assert out["process_peak_mb"] == 200.0
    assert out["children_peak_mb"] == 100.0


def test_snapshot_on_this_machine_never_raises():
    out = resources.memory_snapshot()
    assert set(out) >= {
        "container_peak_mb",
        "container_current_mb",
        "process_peak_mb",
        "children_peak_mb",
        "limit_mb",
    }


def test_pipeline_saves_a_snapshot_after_the_analysis(repo, monkeypatch):
    import api

    run_id = repo.create_run("Acme", "Principal")

    class Wf:
        def start(self, *a):
            repo.update_run(run_id, status="awaiting_approval")

    monkeypatch.setattr(api, "_repo", lambda: repo)
    monkeypatch.setattr(api, "_workflow", lambda: Wf())
    monkeypatch.setattr(resources, "memory_snapshot", lambda: {"container_peak_mb": 321.0})
    api._run_pipeline(run_id, "Acme", "Principal", [])
    assert repo.get_artifact(run_id, "resources") == {"container_peak_mb": 321.0}


def test_snapshot_is_saved_when_the_analysis_fails(repo, monkeypatch):
    import api

    run_id = repo.create_run("Acme", "Principal")

    class Wf:
        def start(self, *a):
            raise RuntimeError("boom")

    monkeypatch.setattr(api, "_repo", lambda: repo)
    monkeypatch.setattr(api, "_workflow", lambda: Wf())
    monkeypatch.setattr(resources, "memory_snapshot", lambda: {"container_peak_mb": 99.0})
    api._run_pipeline(run_id, "Acme", "Principal", [])
    assert repo.get_run(run_id)["status"] == "failed"
    assert repo.get_artifact(run_id, "resources") == {"container_peak_mb": 99.0}


def test_run_view_shows_resources(repo, monkeypatch):
    import api

    run_id = repo.create_run("Acme", "Principal")
    repo.save_artifact(run_id, "resources", {"container_peak_mb": 321.0})
    api.app.config["EDGE_REPO"] = repo
    try:
        body = api.app.test_client().get(f"/api/runs/{run_id}").get_json()
    finally:
        api.app.config.pop("EDGE_REPO", None)
    assert body["resources"] == {"container_peak_mb": 321.0}
