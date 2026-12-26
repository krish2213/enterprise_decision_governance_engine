# EDGE — Phased Plan (zero cost, live MVP)

Work top to bottom, one phase per branch. Read `CLAUDE.md` first; hosting details are in `DEPLOYMENT.md`; why the plan changed is in `docs/decisions/0005`–`0008`; why scoring became a qualification outcome is in `0012`.

## First release (v2.0) scope — redrafted 2026-12-21
The owner changed the direction from a replay-only demo to a **live, end-to-end MVP**, used for 2–3 demos a day:
- **In:** real live runs on the deployed site (behind an access code), all 7 agents, LangGraph workflow with an approval step, real Zoho CRM push (India data centre) after human approval, Postgres in production, the corporate UI (Home, New analysis, Run, Review, Approval, read-only Audit log), basic CI, hosting on Vercel (frontend) + Render free (backend) + Neon (database), README with measured facts and limitations.
- **Dropped:** the replay-only public mode, the mock CRM in deployments (it stays as a test fake), the 30-pair labelled evaluation and its results table, local Docker / docker compose.
- **Later:** tracing, Promptfoo injection tests (live-model attacks; offline delimiter tests exist), SSE progress (polling for now), image publishing and protected deploys, the optional v1 baseline run.
- **Competition (added 2026-12-22):** after v2 is complete the owner plans to submit EDGE to the Dubai Chamber Digital "Create AI Agent" competition. Rules, deadline and criteria are not yet recorded here; Phases E2 and E3 deepen the agent behaviour judges will look at; Phase G prepares the hand-in.
- **Peer review (2026-12-22):** an outside AI review was triaged; accepted points are folded into the phases below and recorded in `docs/decisions/0009-peer-review-2026-12-22.md`.
- **Scoring redesign (2026-12-23):** the weighted score is replaced by an evidence-backed qualification outcome (`docs/decisions/0012-qualification-outcome.md`). The remaining work is regrouped into four phases: E2, E3, F, G (G now includes the documentation formerly in Phase H).
- **No accuracy claims:** without owner-written labels there is no measure of agreement; the README reports only measured facts (calls per run, citation pass rate, cold-start time).

## Done before the redraft
- **Phase 0 — Freeze legacy:** tag `v1.0.0` and branch `release/v1.x` exist on the remote; `docs/v1-known-limitations.md` written. Not verified: branch protection on `release/v1.x`; v1 rebuilt from the tag.
- **Phase 1 — Hygiene** (`9196f5e`): `.gitignore`, MIT `LICENSE`, pinned direct dependencies, `.env.example` names.
- **Phase 2 — Correctness** (`6c84918`…`7752479`): run-scoped repository with Alembic, failed-review state, per-run documents, `insufficient_evidence`, CRM adapters, LLM budget, Serper with cache, untrusted-text delimiters, CORS and upload validation, `/healthz`, `/api/version`, JSON logs with request ids.
- **Phase 3 — Scoring** (`0680fe4`, `scoring-hardening`): typed rule scoring, evidence verification, Python recompute, scoring tool reads stored contexts only, typed profiles stored per run.
- **Phase 5a — Review step** (PR #4): Advocate, Skeptic and the deterministic arbiter; verified live once (run 2d376f15, 19 Gemini calls).
- **CI** (PR #5): ruff, pytest, frontend build, secret scan; Dependabot opens no PRs.

## Phase A — Redraft the plan (`plan-live-mvp`, docs only)
- [x] `PLAN.md`, `DEPLOYMENT.md`, `CLAUDE.md`, README scope; decision notes 0005–0008; `docs/BLOCKERS.md` open checks.
**Accept:** the docs describe one consistent live-MVP plan; no doc still promises replay-only, a mock CRM in deployment, the evaluation table or Docker.

## Phase B — Fit the free backend (`render-ready`)
- [x] Gemini embedding API behind `edge/embeddings.get_embedder()`; model from `GEMINI_EMBED_MODEL` (`gemini-embedding-001`); cached and counted per run (provider `gemini_embed`). `sentence-transformers`, `langchain-huggingface` and PyTorch removed.
- [x] Vectors stored in the database (`doc_chunks` table, migration 0005) instead of Chroma; principal documents survive restarts. `langchain-chroma` removed.
- [x] Postgres driver (`psycopg[binary]==3.3.10`); `pool_pre_ping` and `pool_recycle` for non-SQLite URLs; CI runs the suite against Postgres too (first run happens on GitHub, not checked locally).
- [x] `edge/serve.py` (`waitress==3.0.2`) and `render.yaml` (free plan, health check `/healthz`).
- [x] `/api/run` uses only the uploads it names; at most 15 LLM requests per minute.
- [x] Memory floor measured offline on Windows (`scripts/measure_memory.py`): API process 222 MB + tool server 139 MB = 361 MB of 512 MB. Not a real run's peak; Render (Linux) is measured in Phase G.
**Accept:** tests pass on SQLite (345 passed, 2026-12-21) and on Postgres in CI; the backend starts with `python -m edge.serve`; memory floor recorded.

## Phase C — LangGraph workflow and approval (`phase-c-langgraph`, merged as PR #23)
- [x] Spike: one CrewAI crew as a LangGraph node, checkpointed, interrupted and resumed (tests with fakes; no live run through the graph yet).
- [x] Graph (`edge/graph.py`): analyse → approval interrupt → CRM push (or rejected). All 7 agents kept, inside one `analyse` node (decision 0008, update 2026-12-22). Checkpoints in the same database, keyed by `run_id`. Postgres checkpointer runs only in CI so far.
- [x] No automatic CRM push: runs end in `awaiting_approval`.
- [x] `POST /api/runs/{id}/approve` and `/reject` record who, when, reason, score and verdict; `decisions` and `audit_log` tables (migration 0006). Not yet behind the access code (Phase E).
**Accept:** a run pauses for approval, survives a backend restart and resumes; reject ends it; every decision is in the audit log. Verified: 360 tests on SQLite locally; CI green on SQLite and Postgres (owner, 2026-12-22).

## Phase D — Zoho CRM via OAuth, India (`zoho-oauth-india`)
- [x] Per-run OAuth: approve → Zoho login (`accounts.zoho.in`) → callback verifies a single-use state (random, stored only as a hash, 10-minute expiry; migration 0007), exchanges the code (online access, Leads create/update and users read scopes), pushes the lead, revokes the token. No refresh or access token stored anywhere (a test reads the SQLite file to check). A failed push waits for a new login (`POST /api/runs/{id}/crm/connect`).
- [x] Non-India accounts get a clear "India accounts only" message (`location`, accounts server and API domain all checked). Region is one constant in `edge/crm.py`.
- [x] Score, verdict and run id go in the lead's Description; `EDGE_*` custom fields only with `ZOHO_CUSTOM_FIELDS=on` (checking that they exist would need another scope).
- [x] The approver's identity is the Zoho account that logs in for the push, recorded in `audit_log` (the typed `actor` is kept as self-declared). A reject has no Zoho login, so its actor stays labelled self-declared.
- [x] `EDGE_CRM_MODE=off|zoho` (default `off`); `ZOHO_REFRESH_TOKEN`, `ZOHO_REGION` and `zoho_crm.py` removed; the mock adapter is a test fake only.
**Accept:** OAuth state, callback and push are tested with fakes (379 tests pass locally, 2026-12-22); the first real push is recorded in `docs/BLOCKERS.md` (Phase G).

## Phase E — Access code and public safety (`access-and-public-safety`)
- [x] `EDGE_ACCESS_CODE` required to start runs, upload, set up the principal, approve, reject and connect Zoho (and for downloads and outreach). Deny by default (no code configured: read-only). Wrong-code attempts rate limited per IP; `EDGE_DAILY_RUN_CAP`; one live run at a time. Client IP behind proxies (`EDGE_TRUSTED_PROXIES`) to be confirmed in E1.
- [x] Without the code: read-only browsing of real past runs (`GET /api/runs`, `GET /api/runs/{id}` with timeline, evidence excerpts around each quote, review, decision, audit and CRM result), redacted (no error contexts, no approver email, no full documents).
**Accept:** every protected route refuses without the code; read-only routes leak no keys or long document text beyond the quoted excerpts. Verified with tests (2026-12-22).

## Phase E1 — Deploy spike on Render (`deploy-spike`)
Moved forward from Phase G so the 512 MB and 0.1-CPU fit is known before the UI is built.
- [x] Owner: Neon project, Render Blueprint from `render.yaml`, secrets in Render (a separate Gemini project and key for the deployment). Claude: checklist (`docs/e1-deploy-spike.md`), `scripts/remote_run.py` and each run's memory peak recorded on the server.
- [x] One real run on Render through the API (run 8293f485, 2026-12-22): figures in `DEPLOYMENT.md` section 9. The spike found and fixed two bugs: the tool server got no keys on Render (its environment is cleaned by mcp; locally `.env` hid it), and evidence-collection errors were marked "recovered" when the run ended.
- [x] Fit: it fits, with a thin memory margin (469 of 512 MB). Plan: trim what the tool server loads in Phase E2 (step 0); run the tools in-process only if that is not enough (owner may veto). Duration (131 s) fits.
- [ ] Client-IP check (`proxy-check`) deferred to Phase G, where Vercel changes the proxy hops anyway.
**Accept:** measurements recorded in `DEPLOYMENT.md`; the backend stays private (access code on) until Phase G.

## Remaining work — four phases

### Phase E2 — Evidence and outcome (`agent-depth`)
The core of decision 0012. Each step: failing test first, one commit, calls and memory noted.
- [x] **0. Groundwork.**
  - [x] CrewAI and `crewai-tools` 1.15.54, `mcp` 1.30.0: the latest releases that pass the suite (`mcp` 2.x is blocked by CrewAI's `mcp<2`). 445 tests passed in a fresh venv. Offline memory floor 362 → 377 MB. Details are in B3. The live smoke run comes with the step 7 run.
  - [x] `crewai-tools` replaced by `mcpadapt` 0.1.20 and a small EDGE adapter (decision 0013, owner-approved 2026-12-24): importing `crewai_tools` loaded every bundled tool into the API process.
  - [x] Tool-server trim: embeddings use plain HTTPS instead of the google-genai SDK (the request is checked against the SDK's own), and `numpy` is no longer preloaded. Tool server 132 → 91 MB; floor 377 → 336 MB (Windows). In-process tools are not needed. The Render figure comes with the step 7 run.
  - Already on the branch: `remote_run` wakes the server before every command (ba8dc93); decision 0011 and the E1 results.
- [x] **1. Diagnosis** (2026-12-23). `remote_run show` breaks the claims down per dimension and side, and lists each dropped claim with its reason. Run 8293f485:
  - **Written and rejected.** The client need was written once and dropped as `quote_not_in_source`. The agent reworded the source while quoting it ("Burger King's current strategic priorities include…" where the uploaded document says "The company's current strategic priorities include…"). The check worked as designed; step 2 removes the cause.
  - **Second finding:** a claim was filed under a dimension that does not exist (`target_financial_stability_indicator`) and was silently not counted. Step 2 validates dimension names against a fixed list, and drops and logs unknown ones.
  - The uploaded document is 2,156 characters, well within a full read (step 3).
- [x] **2. Numbered sentences** (2026-12-24; tests with fakes, not yet run live).
  - Sources are stored as numbered sentences. Agents cite `source_id` and sentence numbers, and code copies the text.
  - Old-shape claims keep the substring check.
  - Claim dimensions come from a fixed list; an unknown name is dropped with the reason `unknown_dimension`, never silently ignored.
  - Check: every stored quote matches its source exactly.
- [x] **3. Coverage** (2026-12-24; tests with fakes, not yet run live).
  - [x] Documents up to `EDGE_FULL_READ_CHARS` (default 12,000 characters per scope) are rebuilt from their chunks and read in full, with no embedding call; longer ones use retrieval plus every chunk with a priority, need or compliance sentence.
  - [x] Keyword flags for sentences about priorities, needs, size, compliance and timing, shown in the numbered view (`[4] (priority, need) ...`). On the synthetic Burger King document, the sentence lost in run 8293f485 is flagged `priority, need`.
  - Moved to step 4: the single retry when non-empty sources yield no client need. Step 4 reshapes the Synthesizer's output, and the retry checks that output.
- [x] **4. Need matrix and timing** (2026-12-24; tests with fakes, not yet run live).
  - The Synthesizer lists needs (cited sentences; stated priority or passing mention), facts (employees, regulation, financial distress), and timing signals with a date. If non-empty client sources yield no verified need, a CrewAI guardrail asks it once more; the second answer is always accepted, so the task never fails over it (the retry moved here from step 3).
  - The Scorer labels all needs against principal services in its existing answer (no extra call): Direct, Partial, None or Unknown, with a one-line reason; code copies the service quote.
  - The principal analyst outputs services and quoted limits (`min_employees`, `unsupported_regulation`); otherwise `EDGE_MIN_CLIENT_EMPLOYEES` (100) and `EDGE_UNSUPPORTED_REGULATIONS` (empty = not applicable) apply, and the record says which.
  - Code (`edge/needs.py`) verifies every item: right side (needs from client sources, services from the principal's), existing sentences, unique ids, valid labels. Each dropped item keeps its reason; a need without a valid label stays Unknown, marked "filled in by code". Stored as the `need_matrix` artifact with counts; the run timeline shows the counts.
  - Timing window `EDGE_TIMING_WINDOW_MONTHS` (6): a signal counts from 6 months before the run onwards, upcoming dates included; a month counts if any of its days is inside. The date is the agent's reading of the cited text (news dates are often relative) and is labelled so; the E3 cross-check judges it.
  - This also covers B15: the prompts tell the Synthesizer that a capacity the client requires of a partner is a need, and the analyst that a delivery capacity is a service.
  - Additive: the weighted score still runs until step 5 replaces it.
  - Live run 0873f605 (2026-12-24, 15 Gemini calls + 1 embedding, 0 Serper credits, 147 s, program memory 339.7 of 512 MB): reached `awaiting_approval`; the Auditor called the review tool itself; no retry was needed. 7 services, 4 needs (all stated priorities): 3 Direct, 1 Partial. The 5,000-location requirement (B15) became need N3. Findings, fixed after the run (tests with fakes, not yet run live):
    - All 4 timing signals had no date: Serper gives news dates as relative text ("3 days ago"), which the agent cannot turn into a date. Code now turns them into calendar dates against the time the result was fetched (stored with each cached result; older cache entries use the time they were stored), and news text reads `published YYYY-MM-DD`. A date written in the cited text is recorded as `date_read_by: source`.
    - Two of the 4 listed signals were not timing events (holiday traffic, a pilot practice). The prompt now limits timing signals to a project, tender, expansion or leadership change, and excludes sales, traffic, promotions and long-term targets.
    - N1 bundled three needs into one; N3 was matched Partial to an analytics platform because the principal's capacity (4,000 locations) was not listed as a service. The prompts now ask for one need per object and for a stated capacity as its own service.
    - Two facts were dropped as `unknown_source`. Dropped items now keep the source_id they cited, so the next run shows why.
  - Live run 407995e6 (2026-12-24, after the fixes; 15 Gemini calls + 1 embedding, 0 Serper credits, 107 s, program memory 340.6 MB): 9 services including "supports over 4,000 QSR locations"; 5 separate stated-priority needs, 4 Direct and 1 None; 1 news timing signal dated 2026-12-19 from its `published` date, inside the window. Two further findings, fixed (tests with fakes):
    - N5 ("at least 5,000 locations") was labelled Direct against "over 4,000 locations". The match rules now say a smaller stated figure is Partial at most, with both figures in the reason. Step 6's label challenges and the E3 cross-check remain the checks on this.
    - The headcount fact cited `web_company_size_and_scale` without the part after the colon. When a run has exactly one source of the cited kind, code now points the item at it and keeps the id as written in `cited_as`; with several it stays `unknown_source`.
- [x] **5. Outcome rules** (2026-12-24; tests with fakes, not yet run live).
  - The six ordered rules live in code (`edge/outcome.py`, `decide`), with a test for each rule and for the first-match order. The `outcome` artifact stores the outcome, the rule and why it fired, each deal-breaker check (proven, clear, not found, not applicable, unknown or disputed) and the gaps; `rubric_version` is "2". The run timeline, the pipeline summary, `GET /api/runs/<id>` and `remote_run` show it.
  - It reads only the verified need matrix, the source kinds the run collected and the fetch stages that failed. Disputed items are an input, empty until step 6 and E3 fill it.
  - Moved to steps 6 and 7: retiring the weighted dimensions, the 0.6 threshold and the cosine demand fit. The review still adjusts dimension scores (step 6) and the reporter and CRM still read the score (step 7), so the score keeps running beside the outcome until those move over; removing it here would leave them without input. Embeddings remain for retrieval only.
- [x] **6. Agents and review** (2026-12-25; tests with fakes, not yet run live).
  - The review is a code step after need matching (`edge/review.py`, `review(...) -> ReviewResult`); it no longer depends on the Auditor calling a tool, so the interim `run_by: pipeline` fallback (run 819f9348) is gone. The review tool, the weighted dimensions, the 0.6 threshold, the cosine demand fit and the bounded rescoring are removed (`edge/scoring.py`, `edge/rules.py`, `edge/profiles.py`, `edge/review_tool.py`, the `calculate_relevance_score` tool, `EDGE_REVIEW_MAX_CHANGE`).
  - The Advocate may challenge needs labelled None, Partial or Unknown and proven deal-breakers; the Skeptic needs labelled Direct or Partial, timing signals in the window, and deal-breakers found clear or not found. At most 3 challenges each, one per item, each with a reason and cited sentences. The arbiter accepts a challenge only when its cited sentences exist (code copies the quote); accepted items become disputed and the outcome is decided again. Two LLM calls; none when nothing is challengeable (`skipped`) or `EDGE_REVIEW_DEBATE=off` (`disabled`). An error or unparseable reply fails the run.
  - A disputed need still counts as a verified need (rule 2), cannot count towards Pursue (rule 4), and cannot make every need None (rule 3).
  - The Auditor writes the approver note (note and up to 3 facts to verify first); the Reporter writes a 4-field executive report. Both read the code-decided findings wrapped as untrusted derived data and cannot change the outcome; a missing note or report fails the run. The Scorer and Auditor have no tools.
  - Outreach is drafted only for Pursue and Qualify Further.
  - Tests: the review prompt and the Auditor's and Reporter's inputs are wrapped in the untrusted-data delimiters; review failure, disputes, missing outcome and the outreach gate in `tests/test_pipeline_offline.py`.
- [x] **7. Records, API and CRM** (2026-12-25; tests with fakes, not yet run live).
  - Each run's outcome carries `rubric_version` "2". The public run list and run view show new runs as outcomes; older runs keep their score, labelled "scored with rubric v1".
  - `GET /api/runs/{id}` returns the outcome, rule, need matrix, gaps and review challenges; `pipeline_output` and the `report` artifact carry the outcome instead of scores.
  - Zoho: `EDGE_Verdict` = outcome, `EDGE_Check_Status` (the cross-check status; "Not cross-checked" until E3 added the cross-check), `EDGE_Score` left empty; Lead Status from the outcome (Pursue: Pre-Qualified; Qualify Further and Insufficient Evidence: Not Contacted; Monitor: Contact in Future; Do Not Pursue: Not Qualified); Description lines name the outcome and check status.
  - `remote_run`, `smoke_live` and `export_run` print the outcome, rule, checks and challenges; old runs print as before.
- **Live run 6c121557** (2026-12-25, steps 0–7 deployed; 11 Gemini calls, 0 Serper credits (cached), 89 s, program memory 325.3 of 512 MB, tool server 95.7 MB): reached `awaiting_approval` with the review completed (the Skeptic disputed the one timing signal) and 12 of 12 cited items verified. **Not accepted:** the run stored no `client_doc` source. The Synthesizer did not read the uploaded document through its tool, so its only need came from web text (labelled None, giving Do Not Pursue by rule 3). Fixed (tests with fakes): code now reads the principal's documents and the run's uploaded client documents (whole when short, retrieval when long) and puts them in the Company Analyst's and the Synthesizer's tasks, wrapped and numbered; those two agents no longer have tools, which also saves their tool-call turns. A document read error fails the run. `remote_run` no longer prints rubric v1 lines for outcome runs. The acceptance run is to be repeated.
- **Live run 95c6e06e** (2026-12-25, acceptance run, after the fix): **Monitor, rule 5** (two Direct stated priorities, no dated timing signal in the window). 11 Gemini calls (context and matching 6, review and approver note 3, report 2; no outreach for Monitor), 0 embedding calls, 0 Serper credits (cached results), 94 s. 15 of 15 cited items verified; `client_doc` stored. 5 stated-priority needs from the uploaded document: 2 Direct, 2 Partial, 1 None. The 5,000-location need is Partial against "over 4,000" (the figure rule works). The review disputed N4 (Advocate) and N5 (Skeptic). Deal-breakers: size clear (34,248 employees), regulation not applicable, distress clear. Memory: program memory peak 375.2 of 512 MB (API 341.4, tool server 95.8); the container peak including file cache touched 512.0, which the kernel reclaims. No timing signal was listed this time; in run 6c121557 the one listed (the Walmart delivery deal) was disputed by the Skeptic.
  - Open for E3: the arbiter accepts any challenge whose quote exists, so weak challenges dispute items. The N4 challenge argues that a cold chain supports digital delivery. The cross-check judges whether a quote supports its claim, and the approver sees every disputed item with its quote.

**Accept** (met 2026-12-25):
- [x] Tests pass on SQLite and Postgres (CI): green on the final E2 PR (owner, 2026-12-25).
- [x] One live run on Render (95c6e06e), recording: outcome and rule, Gemini calls, Serper credits, peak memory, claims verified.
- [x] `EDGE_LLM_MIN_CALLS_PER_RUN` updated from that run: 25 to 16.
- [x] `docs/api-changes.md` updated.

### Phase E3 — Cross-check and decision aids (`decision-aids`)
- [x] **Groq cross-check** (2026-12-25; tests with fakes, not yet run live).
  - Owner, 2026-12-25: model `openai/gpt-oss-120b`, free plan, 10 requests a minute, 100 a day, 8,000 tokens a minute, 200,000 a day (Groq console); `GROQ_API_KEY` set in Render. Groq's terms for a public site are still open (B16).
  - `edge/crosscheck.py` (`cross_check`, pure) and `edge/groq.py` (the HTTP client, through `requests`; no new package). Code step after the review, before the approver note.
  - Claims: each need (its quote states it), each Direct or Partial match (need and service quotes), the headcount behind the size check, a proven regulation or distress finding, each timing signal in the window, and each accepted review challenge. Each claim's quote is shown with one sentence either side. Groq never sees the outcome, the rule or Gemini's confidence.
  - A rejected claim disputes its item; a rejected challenge stops disputing its item; the outcome is decided again.
  - Requests are packed so the prompt plus 2,500 tokens for reply and reasoning stay under 5,000 tokens, and spaced to the per-minute limits; daily limits read the usage counts. Verdicts are cached by claim, evidence and model.
  - Status: "Cross-checked" (every claim judged), "Partly cross-checked" or "Not cross-checked" (no key, Groq down or over its limits, unreadable reply), with the reason. The run never fails over it.
  - Live run e6775060 (2026-12-25): "Not cross-checked", because `GROQ_MODEL` was not set in Render. The reason now names the missing setting, and `render.yaml` lists both Groq settings.
  - Live run 9ec1f60a (2026-12-25): Groq ran (4 requests, 8,404 tokens) and rejected two weak matches (N1 against the principal's company description; N5's taste consistency against commodity costs). 8 of 19 claims went unchecked, and only the first failure cause was shown. Its 3 timing signals (traffic, a promotion, a product launch) were among the unchecked, so the run reached Pursue on them. Fixed (tests with fakes): every failure is recorded and printed; a cut-off reply is named; unchecked claims are retried once in smaller batches; and, by owner decision, Pursue needs a cross-check-confirmed Direct match and timing signal (rubric 3, decision 0012). The review stage took about 130 s, mostly waiting for the 8,000 tokens-a-minute limit.
  - Live run 235bd45d (2026-12-25, rubric 3; 9 Groq requests, 13,844 tokens; 405 s, mostly spacing for 8,000 tokens a minute): Monitor; 14 of 19 claims judged. Verdicts were lost when the model answered "N3" for a claim labelled "N3:match", and one 7-claim batch came back unreadable. Fixed (tests with fakes): prompts number claims C1..Cn; replies use Groq's strict JSON schema (structured outputs, supported for `openai/gpt-oss-120b`, owner's check of Groq's docs 2026-12-25) whose ids are exactly the batch's, validated with Pydantic, with a lenient fallback; failures quote the reply's first 160 characters. `include_reasoning: false`; reasoning effort `medium` with 2,500 tokens for reply and reasoning. Not yet run live.
  - Live run 9c59d500 (2026-12-26, after the strict schema; Burger King against the FlameX principal): **Cross-checked**, all 16 claims judged in 3 Groq requests (7,526 tokens), no reply unreadable. 11 Gemini calls, 0 Serper credits, 223 s (about 135 s in review and cross-check, mostly spacing for 8,000 tokens a minute because each request reserves prompt plus 2,500), 17 of 17 items verified, program memory peak 383.6 of 512 MB. Groq rejected 4 matches (N1, N2, N3, N5) and the Skeptic's challenge on the timing signal. Outcome Qualify Further (rule 4). Findings, fixed (tests with fakes): first-call questions were paired with the wrong items (an item read "If N1 is cleared of its dispute" without saying what N1 is), so open items and disputed gaps now name their subject; a disputed Partial need is now also tried as Direct or None (the Advocate and Groq both said N2 was more than Partial); "over 18,000 restaurants" was filed as a headcount, so counts of restaurants, stores, locations and similar no longer count as employees.
- [x] **What could change the outcome** (2026-12-25; tests with fakes, not yet run live). `could_change` in `edge/outcome.py`: each open item (dispute, Unknown or Partial need, Direct passing mention, unknown check, missing headcount, unconfirmed item, undated or missing timing signal) settled one way at a time, the same rules re-applied, and only changes to the outcome listed. A settled item counts as confirmed (a person checked it). Items are not combined. Shown in the outcome, the approver note's inputs, `remote_run`, the export and the Zoho Description; no LLM call.
- [x] **First-call questions** (2026-12-25; tests with fakes, not yet run live). The Outreach Strategist gets the open items (what could change the outcome first, then the gaps) as Q1..Qn, wrapped as derived data, and writes up to 5 questions in the same call (no extra LLM call). Code keeps only one question per listed item and counts the rest as dropped (`edge/outreach.py`). Outreach is still drafted only for Pursue and Qualify Further.
- [x] **Override** (2026-12-25; tests with fakes, not yet run live). `approve` takes `override_outcome` and a required `override_reason`; the `override` artifact keeps the original beside it with the actor and cross-check status; the decision records the final outcome; the audit entry records the cross-check status and the override; Zoho gets the final outcome, with the approver's reason first in the Description. Reject cannot override; rubric v1 runs cannot.
- [x] **Synthetic prospects** (lighter version, owner 2026-12-26; done 2026-12-26: 5 of 6 matched on the first run, the sixth after a prompt fix; see `docs/synthetic-prospects.md`). Six fictional prospects in `inputs/synthetic/` (each labelled synthetic in its first line), one per outcome rule against the FlameX principal; the owner approved the intended outcomes (`inputs/synthetic/prospects.json`). Each is run once with `remote_run` (6 runs, inside `EDGE_DAILY_RUN_CAP` 10): every rule seen live at least once. The reruns for stability were dropped for now (about 12 to 15 runs; can be added later if the competition asks). Report: each fixture matched or not, with calls and check status. No accuracy claims.
- [x] **Supplier requirements** (owner, 2026-12-26; rubric 4; tests with fakes, not yet run live). Conditions a supplier must meet (certification, licence, law, security or privacy standard, data location, insurance) are listed apart from needs and checked against the seller's cited credentials as Met, Not met or Unknown, with code checks. Mandatory, whole deal, proven not met and no plan gives Do Not Pursue; other unresolved mandatory ones give Qualify Further; preferred ones never gate. No certification or industry is named in code. See decision 0012.
- [x] ~~**Conditional: hybrid search.**~~ Not needed: the synthetic runs missed no document sentence (2026-12-26). Combined keyword (BM25) and meaning-based search with rank fusion (RRF), only if the reruns show document sentences still being missed.

**Accept:**
- [x] Tests with fakes, including the Groq outage (609 pass locally, 2026-12-26; CI result on the final E3 pull request to be confirmed by the owner).
- [x] One live run with the cross-check, recording Groq calls per run: 9c59d500, Cross-checked, 3 requests (7,526 tokens); the synthetic runs used 1 to 2 requests each.
- [x] The six synthetic-prospect results recorded in `docs/synthetic-prospects.md` as measured facts (matched or not).

### Phase E4 — The Researcher (on `phase-f-ui`; owner, 2026-12-26; decision 0014)
- [x] **Loop and tests with fakes** (2026-12-26). `edge/research.py`: a LangGraph subgraph (plan, decide, act, check, finalise) after the cross-check. Same Gemini key and budget. At most 2 items, 4 searches, 2 page reads, 10 Gemini calls and 3 minutes per run; it stops after 2 empty steps. Supporting and opposing searches per web item, neutral questions, only URLs a search returned, page text only, company and date checks by code, no client document text in prompts or queries, no CRM tool. Findings merged, cross-check and rules re-run; `research` artifact in `GET /api/runs/<id>`. `EDGE_RESEARCH` on/off; skips below 300 Serper credits; a failed loop leaves the decision as it was.
- [x] **Independent review fixes** (2026-12-26; tests with fakes): second cross-check on the post-research outcome, unconfirmed findings disputed, rejections kept across passes, date formats and strict dating, whole-name company check, refused actions and `not_tried`, event-specific refutation, one shared per-minute limiter with 75 s of 429 backoff, malformed replies never cached, README and CLAUDE.md claims corrected. B18 settled with one real page read.
- [x] **After live run 51beccdd** (2026-12-26; tests with fakes): the Researcher's `priorities` web item (at most 2 needs from fetched pages, labelled by the Scorer, judged by the cross-check, left out of the rules unless confirmed); the Synthesizer keeps only current priorities, plans or problems, and code drops results already achieved and legal, tax or supplier wording; unreadable agent replies are never cached, asked once more, then stop the run; `/api/version` reads Render's `RENDER_GIT_COMMIT`.
- [x] **After live run 565270c5** (2026-12-26; tests with fakes; caps unchanged): today's date and source-type queries, each result's domain and snippet shown with the company's own site marked, a second search before a weak page, collected news and web links readable, a stated or launched plan counts as a need while a past opening does not.
- [x] **After live runs a6654743 and f10b479e** (2026-12-26; tests with fakes; caps unchanged): requirements matched to credentials by each standard named (scope recorded as unconfirmed); the open items behind the fired rule are eligible; the cross-check sends shared evidence once, counts Groq's real token use, stops after 2 minutes per pass, runs as its own stage, sends section headings, words Partial as covering part, and drops a rejected public-page requirement; outreach placeholders are rejected, retried once, then shown as not generated; timing excludes promotions, menu items and traffic news; the company check accepts "the Company" and legal names; the last page read waits for a search; CrewAI verbose output is off; dropped needs keep their text.
- [ ] **Before the demo** (owner, 2026-12-26): cached searches expire after 24 hours; embedding calls are capped.
- [ ] **One live run:** report the real Gemini calls, Serper credits (including the scrape endpoint's real cost, BLOCKERS B18) and peak memory. Then stop and show the owner.
- [ ] **UI timeline** of the plan and steps (in Phase F's Run and Review screens).
- [ ] **Small evaluation** (owner, 2026-12-26): about 10 saved cases, comparing no loop, fixed follow-up queries and the Researcher; report items resolved and wrong flips. What counts as a wrong flip needs the owner's labels (never invented). Then the README.

### Phase F — Corporate UI (`phase-f-ui`)
- [ ] **Design system:** the `CLAUDE.md` tokens, light and dark themes, self-hosted IBM Plex Sans and Source Serif 4, shadcn/ui on Tailwind, an 8-px grid, one page-header pattern, numbers right-aligned in tabular figures, no gradients. The owner's logos (`frontend/public/brand`) are used here, and the palette matches them (owner, 2026-12-23): logo orange accent, logo ink text, tokens in `CLAUDE.md`.
- [ ] **Wake-up experience:** the shell renders at once; the backend is pinged on first load; a calm status strip shows elapsed time and a skeleton of the real page while the free server starts; actions stay disabled, with the reason, until it is ready.
- [ ] **Screens:**
  - Home (real past runs, with their outcome).
  - New analysis, with the data note: "documents are sent to Gemini's free tier, which may use them" (decision 0012).
  - Run (agent timeline with status, duration and calls).
  - Review: the outcome and its rule; the need matrix with both quotes highlighted in their sources; fit, timing and risk shown separately; per claim its source type, date, check status and any opposing quote; Advocate/Skeptic challenges.
  - Each cited part of a claim is shown separately with its own highlight (`parts` in the API); separate sentences are never shown as one quote.
  - Approval: outcome, gaps, cross-check status, what could change the outcome, approve or reject with reason, override with reason, then Connect Zoho CRM.
  - Read-only Audit log.
  - Old runs render as rubric v1.
- [ ] **On every screen:** loading, empty and error states; keyboard navigation; visible focus; mobile layout.
- [ ] **Remove:** the v1 wizard, `recharts`, the PDF export and unused packages. Close their Dependabot pull requests.

**Accept:** `npm run build` is clean, a keyboard-only run-through works, and there are no unused dependencies.

### Phase G — Go live and hand in (`deploy-live`; includes the former Phase H)
- [ ] **Owner:**
  - Vercel project `edge-business`.
  - Zoho API Console client (zoho.in) with redirect `https://edge-business.vercel.app/api/crm/zoho/callback`.
  - Zoho custom fields `EDGE_Verdict`, `EDGE_Check_Status` and `EDGE_Run_ID`, if the Free edition allows them (B16).
  - Groq key in Render.
- [ ] **Claude:**
  - `frontend/vercel.json`.
  - ~~`render.yaml` maps Render's commit variable to `git_sha`~~: done in code instead; `/api/version` reads `RENDER_GIT_COMMIT` (2026-12-26).
  - `EDGE_TRUSTED_PROXIES` set for Vercel → Render, confirmed with `proxy-check`.
  - The runbook (deploy, roll back, rotate keys, tear down).
- [ ] **Smoke on the live URLs:**
  - `/healthz` and `/api/version`.
  - One full run starting with the backend asleep, then approve.
  - The first real Zoho push, with the lead visible in Zoho, closing the B6 and B16 checks.
  - Record calls per run, peak memory and cold-start time.
- [ ] **Competition:**
  - A judges' access code (rotated afterwards).
  - A short recorded walkthrough of a full run, including the Zoho push.
  - The competition write-up, once the owner supplies the rules and deadline.
- [ ] **README:**
  - Problem, Mermaid architecture, live URL, quickstart, measured facts.
  - Limitations: free-tier sleep, 512 MB, quota, "a verified quote proves the text exists, and the cross-check is a second model's opinion".
  - One page on users and value.
  - A link to the archived v1 tag. Decision notes kept current.

**Accept:**
- The full flow works on `edge-business.vercel.app` from a sleeping backend.
- The README claims match the implemented behaviour.

## Optional backlog
- Tracing (Langfuse or Phoenix).
- Promptfoo injection tests.
- SSE progress.
- Release pipeline.
- Resume a run from its last stage.
- v1 baseline run.
- Docling for PDF tables.
- Run the tools in-process (only if the E2 memory trim is not enough).

Retired by decision 0012:
- Score calibration.
- The weighted rubric.
- The optional rebuttal round.
- The Gemini self-judge claim check.
