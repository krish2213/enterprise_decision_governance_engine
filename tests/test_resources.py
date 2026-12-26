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
        assert who == "self"  # children's peak is not used (see memory_snapshot)
        return Usage(204800)

    out = resources.memory_snapshot(cgroup_dir=tmp_path, rusage=rusage)
    assert out["process_peak_mb"] == 200.0
    assert "children_peak_mb" not in out


def test_snapshot_on_this_machine_never_raises():
    out = resources.memory_snapshot()
    assert set(out) >= {
        "container_peak_mb",
        "container_current_mb",
        "container_anon_peak_mb",
        "container_anon_now_mb",
        "container_file_now_mb",
        "process_peak_mb",
        "tool_server_peak_mb",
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
    monkeypatch.setattr(resources, "memory_snapshot", lambda **kw: {"container_peak_mb": 321.0})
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
    monkeypatch.setattr(resources, "memory_snapshot", lambda **kw: {"container_peak_mb": 99.0})
    api._run_pipeline(run_id, "Acme", "Principal", [])
    assert repo.get_run(run_id)["status"] == "failed"
    assert repo.get_artifact(run_id, "resources") == {"container_peak_mb": 99.0}


def test_run_view_shows_resources(repo, monkeypatch):
    import api

    run_id = repo.create_run("Acme", "Principal")
    repo.set_public_sample(run_id, True)  # opened without the code
    repo.save_artifact(run_id, "resources", {"container_peak_mb": 321.0})
    api.app.config["EDGE_REPO"] = repo
    try:
        body = api.app.test_client().get(f"/api/runs/{run_id}").get_json()
    finally:
        api.app.config.pop("EDGE_REPO", None)
    assert body["resources"] == {"container_peak_mb": 321.0}


STATUS = """Name:\tpython
VmHWM:\t  204800 kB
VmRSS:\t  153600 kB
RssAnon:\t  102400 kB
RssFile:\t   51200 kB
"""


def test_process_status_reads_peak_rss_and_its_anon_and_file_parts(tmp_path):
    path = tmp_path / "status"
    path.write_text(STATUS)
    assert resources.process_status(path) == {
        "peak_mb": 200.0,
        "rss_mb": 150.0,
        "anon_mb": 100.0,
        "file_mb": 50.0,
    }


def test_process_status_without_proc_is_all_none(tmp_path):
    assert set(resources.process_status(tmp_path / "absent").values()) == {None}


def test_cgroup_stat_separates_program_memory_from_file_cache(tmp_path):
    (tmp_path / "memory.stat").write_text("anon 314572800\nfile 104857600\nkernel 1048576\n")
    assert resources.cgroup_stat(tmp_path) == {"anon_mb": 300.0, "file_mb": 100.0}
    assert resources.cgroup_stat(tmp_path / "absent") == {"anon_mb": None, "file_mb": None}


def test_sampler_keeps_the_highest_program_memory_seen():
    import threading

    values = iter([100.0, 340.0, 220.0])
    done = threading.Event()

    def read():
        try:
            return {"anon_mb": next(values), "file_mb": 1.0}
        except StopIteration:
            done.set()
            return {"anon_mb": None, "file_mb": None}

    with resources.AnonSampler(read=read, interval=0.001) as sampler:
        assert done.wait(5)
    assert sampler.peak_anon_mb == 340.0


def test_snapshot_uses_the_sampler_and_the_tool_servers_own_record(tmp_path):
    (tmp_path / "memory.stat").write_text("anon 209715200\nfile 52428800\n")

    class Sampler:
        peak_anon_mb = 400.0

    out = resources.memory_snapshot(
        cgroup_dir=tmp_path, rusage=None, sampler=Sampler(), tool_server={"peak_mb": 95.5}
    )
    assert out["container_anon_peak_mb"] == 400.0
    assert out["container_anon_now_mb"] == 200.0 and out["container_file_now_mb"] == 50.0
    assert out["tool_server_peak_mb"] == 95.5


def test_tool_calls_record_the_tool_servers_memory(repo, monkeypatch):
    import mcp_server

    run_id = repo.create_run("Acme", "P")
    monkeypatch.setenv("EDGE_RUN_ID", run_id)
    monkeypatch.setattr(mcp_server, "get_repository", lambda: repo)
    monkeypatch.setattr(resources, "process_status", lambda path=None: {"peak_mb": 97.0})

    @mcp_server.stdout_to_stderr
    def fake_tool():
        return {"ok": True}

    assert fake_tool() == {"ok": True}
    assert repo.get_artifact(run_id, "tool_server_memory") == {"peak_mb": 97.0}


def test_memory_record_failure_never_breaks_a_tool(monkeypatch, caplog):
    import mcp_server

    monkeypatch.setenv("EDGE_RUN_ID", "r1")

    def broken():
        raise RuntimeError("db down")

    monkeypatch.setattr(mcp_server, "get_repository", broken)

    @mcp_server.stdout_to_stderr
    def fake_tool():
        return 7

    assert fake_tool() == 7
    assert "tool server memory not recorded" in caplog.text
