# EDGE — Enterprise Decision Governance Engine

A B2B lead-qualification pipeline. It gathers public and uploaded evidence about a prospect, matches the prospect's needs to a principal company's services, decides a qualification outcome from verified evidence only, has the outcome challenged and cross-checked, drafts outreach, and pushes the lead to Zoho CRM after a human approves.

Two versions exist:
- **v2 (this branch, `main`)** — the rebuilt, auditable app. Deployed as a live MVP (backend on Render; the new UI arrives in Phase F).
- **v1 (legacy)** — archived on tag `v1.0.0` and branch `release/v1.x`; runnable locally, not deployed or maintained. Its limits are in [docs/v1-known-limitations.md](docs/v1-known-limitations.md).

Status, phase by phase: [PLAN.md](PLAN.md). Hosting: [DEPLOYMENT.md](DEPLOYMENT.md). Decisions: [docs/decisions/](docs/decisions/). API changes for the frontend: [docs/api-changes.md](docs/api-changes.md).

---

## What a run does

| Step | Who | What |
|---|---|---|
| 1 | Code | Reads the principal's documents and this run's uploaded client documents (whole when short, retrieval when long) and stores every source as numbered sentences. |
| 2 | Company Analyst (agent) | Lists the principal's services and quoted limits, each citing source sentences. |
| 3 | Client Collector (agent) | Fetches web search and news results through the MCP tool server (Serper, cached). This first evidence is **search-result snippets and headlines only**: no page is opened at this step. |
| 4 | Client Synthesizer (agent) | Lists client needs (stated priority or passing mention; only current priorities, plans or problems: never a result already achieved, legal or tax wording, or standard supplier terms, which code also drops when the quote plainly is one), facts (headcount, regulation, financial distress) and dated timing signals, each citing sentences. Asked once more if no need verifies. |
| 5 | Scorer (agent) | Labels every need against the services: Direct, Partial, None or Unknown, with a one-line reason. |
| 6 | Code | Verifies every citation (the quote is copied from the cited sentences, never typed by an agent) and applies six ordered rules: **Pursue, Qualify Further, Monitor, Do Not Pursue or Insufficient Evidence**, with the rule that fired and the open gaps. Agents never set the outcome. ([decision 0012](docs/decisions/0012-qualification-outcome.md)) |
| 7 | Advocate and Skeptic (review) | Challenge need labels, timing signals and deal-breaker findings, each challenge citing sentences; an accepted challenge marks its item disputed and code decides again. |
| 8 | Code + Groq (cross-check) | A second model judges each quoted claim and each challenge with its surrounding sentences, without seeing the outcome. A rejected claim is disputed; a rejected challenge is dropped. **Pursue needs a Direct match and a timing signal the cross-check confirmed, so without Groq no run reaches Pursue:** a run that would have been Pursue ends in Qualify Further. If Groq cannot run, the run reads "Not cross-checked", never passed. Each pass stops after 2 minutes; claims not judged by then stay unchecked and are never confirmed. A requirement or regulation quoted from a public page that the cross-check rejects is dropped as not about this company; one from the client's own document stays disputed. |
| 8b | Researcher (agent, LangGraph loop) | Works on at most 2 open items that could change the outcome, or that it rests on: plans, searches (a supporting and an opposing query per item), reads at most 2 whole pages a search returned, or reads the seller's documents, and stops on its own or at its caps (10 Gemini calls, 4 searches, 3 minutes). When no need has an undisputed Direct match on a stated priority, or no need is verified, it may look for the company's own stated priorities (its second search looks for plans that are finished or out of date) and add at most 2 needs from fetched pages; the Scorer labels them, never the Researcher. It is told today's date, aims short queries at a source type (annual report, investor relations, press release, CEO interview), sees each result's domain, title, date and snippet, and may also open public news and web links the run already collected. Code checks each finding's quote, company and date, then the cross-check and the rules run again; a finding the cross-check does not confirm is disputed, and a need it found that is not confirmed is left out of the rules. Skipped below 300 Serper credits or with `EDGE_RESEARCH=off`. ([decision 0014](docs/decisions/0014-researcher-agent.md)) |
| 9 | Auditor and Reporter (agents) | Write the approver note and a short executive report. They explain the outcome; they cannot change it. |
| 10 | Outreach Strategist (agent) | Drafts a role-specific email sequence, for Pursue and Qualify Further only. |
| 11 | Human | Approves or rejects in the Approval step (LangGraph interrupt, checkpointed). On approval, a per-push Zoho OAuth login (India data centre) pushes the lead; the token is used once and revoked. |

A verified quote proves the text exists in the source, not that it supports the claim. The cross-check is a second model's opinion, not proof.

---

## Measured facts (live runs on Render, 2026-12-25)

There is no labelled evaluation, so this README makes no accuracy or agreement claims. Only measured facts:

| Fact | Value | Runs |
|---|---|---|
| Gemini calls per complete run | 11 in each run (9ec1f60a included outreach; the report took 2 calls in the others), before the Researcher existed; 11 in 51beccdd, where the Researcher skipped itself. The Researcher adds up to 10, and the Scorer 1 more when the Researcher finds needs: not yet measured live | 6c121557, 95c6e06e, e6775060, 9ec1f60a; 51beccdd |
| Wall time, start to awaiting approval | 89–94 s without Groq; 224 s with Groq (mostly waiting for the 8,000 tokens-a-minute limit) | same |
| Cited items that passed verification | 12/12, 15/15, 18/18, 21/21 | same |
| Groq cross-check | 4 requests, 8,404 tokens; 11 of 19 claims judged, 2 rejected (before the retry fix) | 9ec1f60a |
| Program memory peak (Render, 512 MB limit) | 325–375 MB | same |
| Backend cold start | not yet measured (the service was already awake in these runs) | — |

Four runs on one synthetic prospect (`inputs/burger_king.txt`, labelled synthetic) are not a benchmark; the numbers may vary.

---

## Stack

| Part | Technology |
|---|---|
| API | Flask 3.1 behind waitress (`python -m edge.serve`), JSON logs with request IDs |
| Workflow | LangGraph 1.3 (approval interrupt, checkpoints in the run database) |
| Agents | CrewAI 1.15.54, seven agents; tools over MCP 1.30 (stdio) via `mcpadapt` 0.1.20. An eighth, the Researcher, is a bounded LangGraph loop (decision 0014) |
| Main LLM | Gemini free tier, model from `GEMINI_MODEL` (a Flash-Lite model) |
| Cross-check | Groq free tier, `openai/gpt-oss-120b` (from `GROQ_MODEL`), plain HTTPS through `requests` |
| Embeddings | Gemini embedding API (`GEMINI_EMBED_MODEL`, 768 dimensions), for long documents only |
| Search and news | Serper (web and news), cached in the database |
| Storage | SQLAlchemy 2.0 + Alembic; SQLite locally, Postgres (Neon) in production |
| CRM | Zoho CRM, India data centre, per-push OAuth |
| Frontend | React 19.3, Vite 8.4, Tailwind 4.3 (Phase F in progress: the shell and the runs list are built; the other screens are not) |

Every Gemini and Groq call is counted per node and per run and capped per minute and per day. Gemini responses are cached by a hash of model and input and retried with backoff; Groq verdicts are cached per claim and model, and unjudged claims are retried once. The limits live in configuration ([docs/configuration.md](docs/configuration.md)).

---

## Setup

Requirements: Python 3.13, Node.js 18+, Git.

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt -c constraints.txt
pip install -r requirements-dev.txt -c constraints.txt   # tests and lint
cp .env.example .env   # then fill in the keys; never commit .env
```

`requirements.txt` pins direct dependencies exactly; `constraints.txt` pins everything, from a clean install with Python 3.13.0 on Windows 11 (Linux is exercised by CI and Render).

Keys (all free tiers): `GEMINI_API_KEY` ([AI Studio](https://aistudio.google.com/app/apikey)), `SERPER_API_KEY` ([serper.dev](https://serper.dev/), 2,500 one-time credits), optional `GROQ_API_KEY` ([console.groq.com](https://console.groq.com/)), and for a real CRM push the Zoho client settings. Every variable is described in [docs/configuration.md](docs/configuration.md).

## Running

```bash
python api.py                 # development API on http://localhost:5000
python -m edge.serve          # production server (waitress)
cd frontend && npm ci && npm run dev    # UI on http://localhost:5173
```

Checks (also run in GitHub Actions on every pull request, on SQLite and Postgres, with the frontend build and a secret scan; see [docs/ci.md](docs/ci.md)):

```bash
pytest -q
ruff check . && ruff format --check .
```

Unit tests never call Gemini, Groq, Serper or Zoho; they use fakes.

Live scripts (they use quota):
- `python scripts/remote_run.py --url <backend URL> run` — uploads the synthetic client document, starts a run on the deployed backend and prints the outcome, the rule, the checks and gaps, the cross-check, the need matrix, calls per node and memory. `show RUN_ID` prints a stored run again.
- `python scripts/smoke_live.py` — runs the synthetic pair through the pipeline on this machine and prints the same kind of report.
- `python scripts/export_run.py RUN_ID` — read-only, redacted summary of a stored run (at most 150 lines).

---

## API

| Method | Path | Access code | What |
|---|---|---|---|
| `POST` | `/api/upload/principal`, `/api/upload/client` | yes | Upload a PDF or TXT (type and size checked) |
| `POST` | `/api/run` | yes | Start a run (one at a time, daily cap) |
| `GET` | `/api/runs` | no | Past runs, newest first: all with the code, public samples only without it |
| `GET` | `/api/runs/{run_id}` | no for a public sample (redacted), yes otherwise | Run record: outcome, need matrix, review, cross-check, evidence, usage, memory, CRM mode. A private run answers 404 without the code, like a missing one |
| `POST` | `/api/runs/{run_id}/public` | yes | Turn the run's public-sample setting on or off (`{"public": true}`); runs are private by default |
| `POST` | `/api/runs/{run_id}/approve`, `/reject` | yes | Human decision; approve starts the Zoho login when CRM is on |
| `POST` | `/api/runs/{run_id}/crm/connect` | yes | Retry the Zoho login for an approved run |
| `GET` | `/api/crm/zoho/callback` | — | OAuth return; pushes the lead once |
| `POST` | `/api/access/verify` | — | Check an access code (rate limited) |
| `GET` | `/api/runs/{run_id}/outreach` | no for a public sample, yes otherwise | This run's outreach draft (approval uses the run's own) |
| `GET` | `/api/status/{org}` | no for public samples, yes otherwise | Older: the org's latest run (without the code, its latest public sample; otherwise the same answer as an unknown org) |
| `GET` | `/api/outreach/{org}`, `/api/download/{file}` | yes | Older: outreach of the org's latest run; stored run files |
| `GET` | `/api/check/principal` | no | Whether principal documents are indexed (a count only) |
| `GET` | `/healthz`, `/api/version`, `/api/health` | no | Health and version; `/api/health` names the company being analysed only with the code |

---

## Limits

- Free tiers only: the backend sleeps when idle and has 512 MB of memory; Gemini, Groq and Serper quotas cap how many runs fit in a day (`EDGE_DAILY_RUN_CAP`, default 5).
- Untrusted text (web, news, uploads) is wrapped in delimiters and agents are told to treat it as data; this is a mitigation, not a guarantee, and has not been tested against real injection attempts.
- Agents do not always follow their instructions (for example timing signals that are really promotions; code now drops plain promotions, menu items and traffic news, but only by word lists); the citation check, the review and the cross-check exist for that, and each can still miss.
- The results above come from one synthetic prospect.

Licence: [MIT](LICENSE).
