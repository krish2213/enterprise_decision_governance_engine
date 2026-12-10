from edge import run_context


def test_contexts_are_keyed_per_run(repo):
    a = run_context.RunContext(repo.create_run("A"), "A", repo)
    b = run_context.RunContext(repo.create_run("B"), "B", repo)
    agent_a, agent_b = object(), object()
    run_context.register(agent_a, a)
    run_context.register(agent_b, b)
    try:
        assert run_context.lookup(agent_a) is a
        assert run_context.lookup(agent_b) is b
        assert run_context.lookup(object()) is None  # ambiguous: two runs active
        a.emit("scorer", "t", "a only", "milestone")
        a.set_agent("scorer")
        a.log_stage("Scoring — Started")
        assert repo.list_steps(b.run_id) == []
        assert repo.get_state(a.run_id)["timeline"][0]["stage"] == "Scoring — Started"
        assert repo.get_run(a.run_id)["current_agent"] == "scorer"
    finally:
        run_context.unregister_run(a)
        run_context.unregister_run(b)
    assert run_context.lookup(agent_a) is None


def test_single_run_fallback_for_copied_agents(repo):
    a = run_context.RunContext(repo.create_run("A"), "A", repo)
    run_context.register(object(), a)
    try:
        assert run_context.lookup(object()) is a
    finally:
        run_context.unregister_run(a)
