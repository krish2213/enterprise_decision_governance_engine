"""Drive a deployed EDGE backend over HTTP (Phase E1 deploy spike). Standard library only.

    python scripts/remote_run.py --url https://edge-api-xxxx.onrender.com wake
    python scripts/remote_run.py --url ... principal          # index the principal doc
    python scripts/remote_run.py --url ... run                # one full analysis
    python scripts/remote_run.py --url ... show RUN_ID        # print a run again
    python scripts/remote_run.py --url ... public RUN_ID      # show it to visitors
    python scripts/remote_run.py --url ... private RUN_ID     # hide it again
    python scripts/remote_run.py --url ... proxy-check        # client-IP check (see below)

The access code is asked for without echo and is never printed or stored. `run` makes LIVE Gemini and Serper calls on the server, counted against
the deployment's quota and the daily run cap. The default documents are the synthetic
test inputs in inputs/.

wake:         times GET /healthz until the server answers (the free instance sleeps).
principal:    uploads the principal document unless the server already has one.
run:          uploads the client document, starts a run, polls until it stops, then
              prints duration, LLM calls per stage, Serper credits, claims and memory.
show RUN_ID:  prints a finished run again (scoring per dimension, review, open errors,
              memory), unredacted with the access code.
public RUN_ID / private RUN_ID:
              turn the run's public-sample setting on or off. Runs are private by
              default: visitors without the code see public samples only.
proxy-check:  sends wrong codes, each with a different made-up X-Forwarded-For, and
              reports whether the limiter still blocks this machine. Blocks your IP for
              EDGE_ACCESS_WINDOW_SECONDS (15 minutes by default) when it works.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HEADER = "X-Edge-Access"
DONE = {"awaiting_approval", "approved", "completed", "rejected", "failed"}


class Http:
    """Tiny JSON client. request() returns (status, body dict); network errors raise."""

    def __init__(self, base: str, code: str | None = None, timeout: float = 30):
        self.base, self.code, self.timeout = base.rstrip("/"), code, timeout

    def request(self, method, path, body=None, headers=None, data=None, content_type=None):
        h = dict(headers or {})
        if self.code:
            h.setdefault(HEADER, self.code)
        if body is not None:
            data, content_type = json.dumps(body).encode(), "application/json"
        if content_type:
            h["Content-Type"] = content_type
        req = urllib.request.Request(self.base + path, data=data, headers=h, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, _json(r.read())
        except urllib.error.HTTPError as e:
            return e.code, _json(e.read())


def _json(raw: bytes) -> dict:
    try:
        return json.loads(raw or b"{}")
    except ValueError:
        return {"raw": raw[:200].decode("utf-8", "replace")}


def multipart(path: Path) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
        f'filename="{path.name}"\r\nContent-Type: application/octet-stream\r\n\r\n'
    ).encode()
    return head + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode(), (
        f"multipart/form-data; boundary={boundary}"
    )


def wake(http, clock=time.monotonic, sleep=time.sleep, limit=300) -> int:
    start = clock()
    while True:
        try:
            status, body = http.request("GET", "/healthz")
            if status == 200:
                print(f"awake after {clock() - start:.0f} s: {body}")
                _, version = http.request("GET", "/api/version")
                print(f"version: {version}")
                return 0
            print(f"  {clock() - start:4.0f} s: HTTP {status} {body}")
        except OSError as e:  # connection refused/reset or timeout while it starts
            print(f"  {clock() - start:4.0f} s: not answering yet ({type(e).__name__})")
        if clock() - start > limit:
            print(f"no answer within {limit} s")
            return 1
        sleep(5)


def principal(http, doc: Path) -> int:
    _, check = http.request("GET", "/api/check/principal")
    if check.get("ready"):
        print(f"principal already indexed ({check.get('chunks')} chunks); nothing uploaded")
        return 0
    data, ctype = multipart(doc)
    status, body = http.request("POST", "/api/upload/principal", data=data, content_type=ctype)
    print(f"upload {doc.name}: HTTP {status} {body.get('message') or body.get('error')}")
    return 0 if status == 200 else 1


def _stage_line(by_node: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in sorted(by_node.items())) or "none"


def report(run: dict, seconds: float) -> list[str]:
    usage = run.get("usage") or {}
    gemini = usage.get("gemini", {})
    out = [
        f"run_id:        {run.get('run_id')}",
        f"status:        {run.get('status')}"
        + (f" ({run.get('error_message')})" if run.get("error_message") else ""),
        f"wall time:     {seconds:.0f} s (from start request to final status)"
        if seconds == seconds
        else "wall time:     n/a (show)",
        f"Gemini calls:  {gemini.get('calls', 0)} fresh (count against the daily quota), "
        f"{gemini.get('cache_hits', 0)} cached (free)",
        f"  per node:    {_stage_line(gemini.get('by_node', {}))}",
    ]
    serper, groq = usage.get("serper"), usage.get("groq")
    if serper:
        out.append(
            f"Serper:        {serper.get('units', 0)} credits in {serper.get('calls', 0)} "
            f"requests, {serper.get('cache_hits', 0)} cached"
            f" | per node: {_stage_line(serper.get('by_node', {}))}"
        )
    if groq:
        tokens = (usage.get("groq_tokens") or {}).get("units", 0)
        out.append(f"Groq:          {groq.get('calls', 0)} requests, {tokens} tokens")
    for provider in sorted(set(usage) - {"gemini", "serper", "groq", "groq_tokens"}):
        p = usage[provider]
        out.append(f"{provider}:  {p.get('units', 0)} units in {p.get('calls', 0)} calls")
    review = run.get("review") or {}
    if review.get("base_score") is not None:
        out.append(
            f"score:         base {review.get('base_score')} -> reviewed "
            f"{review.get('reviewed_score')} ({review.get('classification')})"
        )
    if review.get("review_status"):
        out.append(
            f"review:        {review.get('review_status')}: "
            f"{review.get('summary') or review.get('adjustment_reason') or ''}"
        )
    out += _scoring_lines(run.get("scoring"))
    summary = (run.get("evidence") or {}).get("summary") or {}
    if summary.get("total") is not None:
        out.append(
            f"claims:        {summary.get('verified')} verified, {summary.get('dropped')} "
            f"failed verification (of {summary.get('total')})"
        )
    out += _claim_lines(run.get("evidence") or {})
    out += _outcome_lines(run.get("outcome"))
    out += _cross_check_lines(run.get("cross_check"))
    out += _research_lines(run.get("research"))
    out += _need_lines(run.get("need_matrix"))
    out += _step_lines(run.get("steps") or [])
    mem = run.get("resources") or {}
    keys = (
        "container_anon_peak_mb",
        "container_anon_now_mb",
        "container_file_now_mb",
        "container_peak_mb",
        "process_peak_mb",
        "tool_server_peak_mb",
        "limit_mb",
    )
    out.append(
        "memory (MB):   program memory peak {container_anon_peak_mb} (app plus MCP child, "
        "whole container, sampled each second during the run; now "
        "{container_anon_now_mb}, plus file cache {container_file_now_mb}); container "
        "peak incl. cache {container_peak_mb}; API process peak {process_peak_mb}; "
        "tool server (MCP child) peak {tool_server_peak_mb}; limit {limit_mb}".format(
            **{k: mem.get(k) for k in keys}
        )
    )
    if mem.get("container_anon_peak_mb") is None:
        out.append(
            "               program memory not recorded: read it in Render, service "
            "edge-api > Metrics > Memory, around this run's time"
        )
    for e in run.get("errors") or []:
        out.append(
            f"open error:    {e.get('stage')}/{e.get('agent')}: {e.get('error_type')}: "
            f"{e.get('error_message')}"
        )
    return out


# Timeline steps worth reading after a run: the need matrix counts, the Synthesizer's
# retry, and any warning (for example the review run by the pipeline).
SHOWN_STEP_TOOLS = ("need_matrix", "need_retry")


def _short(text, limit: int = 90) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _outcome_lines(o: dict | None) -> list[str]:
    """The decision 0012 outcome: the rule that fired, each deal-breaker check, the gaps."""
    if not o:
        return []
    out = [
        f"OUTCOME:       {o.get('outcome')} (rule {o.get('rule')}: {o.get('rule_text')})",
        f"  why:         {o.get('reason')}",
    ]
    for name, c in (o.get("deal_breakers") or {}).items():
        extra = f", figure {c['figure']} vs minimum {c.get('minimum')}" if c.get("figure") else ""
        out.append(f"  check {name}: {c.get('status')}{extra}")
    for g in o.get("gaps") or []:
        out.append(f"  gap ({g.get('kind')}): {_short(g.get('text'))}")
    for c in o.get("could_change") or []:
        out.append(f"  could change: {_short(c.get('text'), 110)}")
    return out


def _cross_check_lines(cc: dict | None) -> list[str]:
    """The Groq cross-check: status and why, then each claim it rejected."""
    if not cc:
        return []
    reason = cc.get("reason") or ""
    if cc.get("failures"):  # the failures are printed one per line below
        reason = reason.split(". ", 1)[0] + "."
    out = [f"cross-check:   {cc.get('check_status')}: {_short(reason, 120)}"]
    claims = {c.get("id"): c for c in cc.get("claims") or []}
    for v in cc.get("verdicts") or []:
        if not v.get("supported"):
            claim = (claims.get(v.get("id")) or {}).get("claim")
            out.append(
                f"  rejected {v.get('id')}: {_short(claim, 70)} | {_short(v.get('reason'), 80)}"
            )
    if cc.get("unchecked"):
        out.append(f"  unchecked:   {', '.join(cc['unchecked'])}")
    for f in cc.get("failures") or []:
        out.append(f"  failure:     {_short(f, 160)}")
    if cc.get("requests") is not None:
        out.append(f"  requests:    {cc['requests']} (retries included)")
    return out


def _research_lines(r: dict | None) -> list[str]:
    """The Researcher (decision 0014): status, outcome before and after, each item's
    result, the plan and every step, rejected ones included."""
    if not r:
        return []
    before = r.get("outcome_before") or {}
    after = r.get("outcome_after") or {}
    u = r.get("usage") or {}
    out = [
        f"research:      {r.get('status')}: {_short(r.get('reason'), 110)}",
        f"  outcome:     {before.get('outcome')} (rule {before.get('rule')}) -> "
        f"{after.get('outcome')} (rule {after.get('rule')})",
    ]
    if u:
        out.append(
            f"  used:        {u.get('llm_calls')} Gemini calls, {u.get('searches')} searches, "
            f"{u.get('page_reads')} page reads"
        )
    for p in r.get("plan") or []:
        out.append(f"  plan:        [{p.get('item')}] {_short(p.get('why'), 90)}")
    for st in r.get("steps") or []:
        what = st.get("query") or st.get("url") or st.get("reason") or ""
        tail = st.get("rejected") and f"REJECTED: {st['rejected']}" or st.get("summary") or ""
        if st.get("error"):
            tail = f"ERROR: {st['error']}"
        direction = f" {st['direction']}" if st.get("direction") else ""
        out.append(
            f"  step {st.get('n')}:{' ' * (7 - len(str(st.get('n'))))}{st.get('action')}{direction} "
            f"[{st.get('item')}] {_short(what, 70)} | {_short(tail, 80)}"
        )
        if (st.get("check") or {}).get("reason"):
            out.append(f"               check: {_short(st['check']['reason'], 100)}")
    for i in r.get("items") or []:
        f = i.get("finding") or {}
        detail = f" | {_short(f.get('value'), 60)}" if f.get("value") else ""
        if f.get("date"):
            detail += f" | {f['date']} ({f.get('date_source')})"
        if f.get("url"):
            detail += f" | {f['url']}"
        note = f" ({i['note']})" if i.get("note") else ""
        out.append(f"  item {i.get('id')}: {i.get('status')}{note}{detail}")
    for a in r.get("added") or []:
        out.append(f"  added:       {a.get('item')} -> {a.get('what')}")
    return out


def _need_lines(m: dict | None) -> list[str]:
    """The need matrix (decision 0012): each need with its label, timing signals, client
    facts, deal-breaker settings and every dropped item with its reason."""
    if not m:
        return []
    out = [
        f"needs:         {m.get('stated_priorities', 0)} stated priorities; counts {m.get('counts')}"
    ]
    services = {s.get("id"): s for s in m.get("services") or []}
    for s in services.values():
        out.append(f"  service {s.get('id')}: {_short(s.get('statement'))}")
    for n in m.get("needs") or []:
        match = n.get("match") or {}
        out.append(
            f"  need {n.get('id')} ({n.get('kind')}): {_short(n.get('statement'))}"
            f" -> {match.get('label')} {match.get('service_id') or ''} by {match.get('matched_by')}:"
            f" {_short(match.get('reason'))}"
        )
    t = m.get("timing") or {}
    out.append(
        f"timing:        {t.get('in_window', 0)} in window of {t.get('window_months')} months"
        f" (as of {t.get('as_of')}); {len(t.get('signals') or [])} listed"
    )
    for s in t.get("signals") or []:
        out.append(
            f"  {s.get('date') or 'no date'} ({s.get('date_status')}, in window "
            f"{s.get('within_window')}): {_short(s.get('statement'))} [{s.get('source_id')}]"
        )
    for f in m.get("facts") or []:
        out.append(
            f"fact:          {f.get('kind')}: {_short(f.get('value'))} [{f.get('source_id')}]"
        )
    for c in m.get("credentials") or []:
        out.append(
            f"credential:    {c.get('id')} {c.get('kind')} ({c.get('basis')}): "
            f"{_short(c.get('statement'))} [{c.get('source_id')}]"
        )
    for r in m.get("requirements") or []:
        basis = f", {r['basis']}" if r.get("basis") else ""
        plan = ", plan stated" if r.get("plan") else ""
        out.append(
            f"requirement:   {r.get('id')} {r.get('level')}/{r.get('scope')} -> "
            f"{r.get('status')}{plan}{basis}: {_short(r.get('statement'), 70)}"
        )
        out.append(f"      why:     {_short(r.get('reason'), 100)}")
    d = m.get("deal_breaker_settings") or {}
    mn, regs = d.get("min_employees") or {}, d.get("unsupported_regulations") or {}
    out.append(
        f"deal-breakers: min employees {mn.get('value')} ({mn.get('source')}); unsupported "
        f"regulations {regs.get('values')} ({regs.get('source')}, applies {regs.get('applies')})"
    )
    for x in m.get("dropped") or []:
        cited = f" (cited {x['source_id']})" if x.get("source_id") else ""
        out.append(f"  dropped {x.get('item')} {_short(x.get('id'), 60)}: {x.get('reason')}{cited}")
    return out


def _step_lines(steps: list[dict]) -> list[str]:
    return [
        f"step:          {s.get('agent')}/{s.get('tool')}: {s.get('detail')}"
        for s in steps
        if s.get("tool") in SHOWN_STEP_TOOLS or s.get("kind") == "warning"
    ]


def _claim_lines(evidence: dict) -> list[str]:
    """Which sources the run stored, and per dimension and side the claims verified and
    dropped (with why), to tell "never written" from "written and rejected". Short
    snippets only: no long document text."""
    out = []
    kinds = evidence.get("sources_by_kind")
    if kinds is not None:
        out.append("sources:       " + (", ".join(f"{k} {n}" for k, n in kinds.items()) or "none"))
    # Per-dimension lines are for runs scored with rubric v1 only; need-matrix runs list
    # their items and dropped items under "needs" (_need_lines).
    verified = [c for c in evidence.get("verified") or [] if c.get("dimension")]
    dropped = [c for c in evidence.get("dropped") or [] if c.get("dimension")]
    dims = sorted({c["dimension"] for c in verified + dropped})
    for dim in dims:
        for side in ("client", "principal"):
            v = sum(1 for c in verified if c.get("dimension") == dim and c.get("side") == side)
            d = sum(1 for c in dropped if c.get("dimension") == dim and c.get("side") == side)
            label = f"{dim}/{side}"
            state = f"verified {v}, dropped {d}" if v or d else "none written"
            out.append(f"  {label:<34} {state}")
    for c in dropped:
        statement = str(c.get("statement") or "")[:120]
        quote = str(c.get("quote") or "")[:80]
        cited = f"sentences {c.get('sentences')}" if c.get("sentences") else f"quote: {quote}"
        out.append(
            f"dropped:       {c.get('dimension')}/{c.get('side')} {c.get('source_id')} "
            f"{c.get('reason')}: {statement} | {cited}"
        )
    return out


def _scoring_lines(scoring: dict | None) -> list[str]:
    if not scoring:  # need-matrix runs have an outcome instead (decision 0012)
        return []
    needs = ", ".join(scoring.get("required_dimensions") or [])
    rule = f"coverage {scoring.get('coverage')} (needs {scoring.get('min_coverage')} and {needs})"
    if scoring.get("score") is None and scoring.get("partial_score") is not None:
        head = (
            f"scoring:       {scoring.get('status')}: no score; partial "
            f"{scoring.get('partial_score')} over {scoring.get('scored_dimensions')} of "
            f"{scoring.get('total_dimensions')} dimensions (not a verdict); {rule}"
        )
    else:
        head = f"scoring:       {scoring.get('status')}, score {scoring.get('score')}; {rule}"
    out = [head]
    for dim, d in (scoring.get("dimensions") or {}).items():
        why = d.get("reason") or d.get("error") or ""
        out.append(
            f"  {dim:<32} {d.get('status'):<22} value {d.get('value')} "
            f"weight {d.get('weight')}" + (f" ({why})" if why else "")
        )
    return out


def _wait_for_memory(http, run_id, view, sleep, tries=6):
    """The memory snapshot is saved just after the status changes: wait for it."""
    for _ in range(tries):
        if view.get("resources"):
            return view
        sleep(5)
        try:
            status, newer = http.request("GET", f"/api/runs/{run_id}")
        except OSError:
            continue
        if status == 200:
            view = newer
    return view


def _question_lines(http, view: dict) -> list[str]:
    """First-call questions from the run's outreach (drafted only for Pursue and
    Qualify Further), fetched for this run by its id."""
    if (view.get("outcome") or {}).get("outcome") not in ("Pursue", "Qualify Further"):
        return []
    run = urllib.parse.quote(view.get("run_id") or "", safe="")
    try:
        status, body = http.request("GET", f"/api/runs/{run}/outreach")
    except OSError as e:
        return [f"first-call questions: not fetched ({type(e).__name__})"]
    if status != 200:
        return [f"first-call questions: HTTP {status} {body.get('error')}"]
    qs = body.get("first_call_questions") or []
    out = [
        f"first-call questions: {len(qs)} (dropped {body.get('first_call_questions_dropped', 0)})"
    ]
    for q in qs:
        out.append(f"  {q.get('about')}: {_short(q.get('question'), 110)}")
        out.append(f"      on: {_short(q.get('open_item'), 100)}")
    return out


def show(http, run_id: str) -> int:
    status, view = http.request("GET", f"/api/runs/{run_id}")
    if status != 200:
        print(f"HTTP {status} {view.get('error')}")
        return 1
    print("\n".join(report(view, float("nan")) + _question_lines(http, view)))
    return 0


def set_public(http, run_id: str, public: bool) -> int:
    """Turn a run's public-sample setting on or off (needs the access code)."""
    status, body = http.request("POST", f"/api/runs/{run_id}/public", {"public": public})
    if status != 200:
        print(f"HTTP {status} {body.get('error')}")
        return 1
    state = "now a public sample" if body.get("public_sample") else "now private"
    print(f"run {body.get('run_id')}: {state}")
    return 0


def run(http, org, principal_name, client_doc, clock=time.monotonic, sleep=time.sleep) -> int:
    upload_ids = []
    if client_doc:
        data, ctype = multipart(client_doc)
        status, body = http.request("POST", "/api/upload/client", data=data, content_type=ctype)
        print(f"upload {client_doc.name}: HTTP {status} {body.get('message') or body.get('error')}")
        if status != 200:
            return 1
        upload_ids.append(body["upload_id"])
    start = clock()
    body = {"org_name": org, "principal_company_name": principal_name, "upload_ids": upload_ids}
    status, started = http.request("POST", "/api/run", body=body)
    if status != 200:
        print(f"not started: HTTP {status} {started.get('error')}")
        return 2
    run_id, last = started["run_id"], None
    print(f"started {run_id}")
    while True:
        sleep(5)
        try:
            status, view = http.request("GET", f"/api/runs/{run_id}")
        except OSError as e:
            print(f"  {clock() - start:4.0f} s: poll failed ({type(e).__name__}); retrying")
            continue
        if status != 200:
            print(f"  {clock() - start:4.0f} s: HTTP {status}")
            continue
        now = (view.get("status"), view.get("current_agent"))
        if now != last:
            print(f"  {clock() - start:4.0f} s: {now[0]} / {now[1] or '-'}")
            last = now
        if view.get("status") in DONE:
            seconds = clock() - start
            view = _wait_for_memory(http, run_id, view, sleep)
            print("\n".join(report(view, seconds) + _question_lines(http, view)))
            return 0 if view["status"] != "failed" else 1


def proxy_check(http, attempts: int = 6) -> int:
    wrong = {HEADER: "wrong-code-" + uuid.uuid4().hex[:12]}
    statuses = []
    for i in range(attempts):
        spoof = f"203.0.113.{i + 1}"  # TEST-NET-3 addresses: never real clients
        status, _ = http.request(
            "POST", "/api/access/verify", headers={**wrong, "X-Forwarded-For": spoof}
        )
        statuses.append(status)
    print(f"statuses: {statuses}")
    if 429 in statuses:
        print(
            "OK: blocked although every request claimed a different IP, so the server reads "
            "the address its proxy saw, not one the client wrote. Next: from another network "
            "(a phone hotspot), `wake` then `proxy-check` again must NOT start at 429; "
            "if it does, everyone shares one limit and EDGE_TRUSTED_PROXIES is too low."
        )
        return 0
    print(
        "NOT OK: never blocked, so a client can choose its own IP. EDGE_TRUSTED_PROXIES is "
        "too high for this route: lower it by one and repeat."
    )
    return 1


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--url", required=True, help="backend base URL, e.g. the onrender.com one")
    p.add_argument(
        "command", choices=["wake", "principal", "run", "show", "public", "private", "proxy-check"]
    )
    p.add_argument("run_id", nargs="?", help="for show, public and private: the run")
    p.add_argument("--org", default="Burger King")
    p.add_argument("--principal", default="FlameX Foods")
    p.add_argument("--principal-doc", default=str(ROOT / "inputs" / "flamexfoods_doc.txt"))
    p.add_argument("--client-doc", default=str(ROOT / "inputs" / "burger_king.txt"))
    p.add_argument("--no-client-doc", action="store_true")
    args = p.parse_args(argv)

    code = None
    if args.command in ("show", "public", "private") and not args.run_id:
        p.error(f"{args.command} needs a run id")
    if args.command in ("principal", "run", "show", "public", "private"):
        code = getpass.getpass("Access code: ")
    http = Http(args.url, code)
    # The free instance sleeps when idle: every command waits for it first.
    awake = wake(http)
    if awake != 0 or args.command == "wake":
        return awake
    try:
        return _command(http, args)
    except OSError as e:  # timeouts and dropped connections: no traceback
        print(f"network error: {type(e).__name__}: {e}. The server may have restarted; retry.")
        return 1


def _command(http, args) -> int:
    if args.command == "principal":
        return principal(http, Path(args.principal_doc))
    if args.command == "proxy-check":
        return proxy_check(http)
    if args.command == "show":
        return show(http, args.run_id)
    if args.command in ("public", "private"):
        return set_public(http, args.run_id, args.command == "public")
    doc = None if args.no_client_doc else Path(args.client_doc)
    return run(http, args.org, args.principal, doc)


if __name__ == "__main__":
    sys.exit(main())
