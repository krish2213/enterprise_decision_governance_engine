# EDGE — Enterprise Decision Governance Engine

EDGE qualifies a B2B lead. Given a seller's documents and a prospect, it collects public and uploaded evidence, matches the prospect's needs to the seller's services, decides a qualification outcome from verified evidence only, has that outcome challenged and cross-checked, drafts outreach, and pushes the lead to Zoho CRM after a person approves.

## How it decides
- **Every quote is copied by code.** Sources are stored as numbered sentences; agents cite sentence numbers and code copies the text, so every stored quote exists in its source. A citation that fails is dropped and logged.
- **Code sets the outcome, not an agent.** Six ordered rules ([decision 0012](docs/decisions/0012-qualification-outcome.md)) give one of **Pursue, Qualify Further, Monitor, Do Not Pursue or Insufficient Evidence**, and the run records which rule fired, the open items and what could change the outcome. There are no scores or weights.
- **Two checks challenge it.** Advocate and Skeptic agents dispute labels with cited sentences. A second model (Groq) then judges each quoted claim without seeing the outcome. Pursue needs a match and a timing signal that this cross-check confirmed; if Groq cannot run, the run reads "Not cross-checked" and cannot reach Pursue.
- **Its own files.** Each analysis reads only the company and prospect files uploaded for it. They are deleted after the retention period.
- **A person decides.** Runs stop at `awaiting_approval`. The approver may override the outcome with a reason; the original is kept. For an approved Pursue or Qualify Further, a one-time Zoho sign-in (India data centre) creates or updates the lead, attaches the report and revokes the token.

A verified quote proves the text exists, not that it supports the claim. The cross-check is a second model's opinion, not proof.

## The agents
| Agent | Role |
|---|---|
| Company Analyst | Lists the seller's services, credentials and stated limits. |
| Client Collector | Gathers web and news search results about the prospect (snippets only). |
| Client Synthesizer | Lists the prospect's needs, requirements, facts and dated timing signals. |
| Scorer | Labels each need against the services: Direct, Partial, None or Unknown. |
| Auditor | Writes the approver note. |
| Reporter | Writes a short executive report. |
| Outreach Strategist | Drafts emails for Pursue and Qualify Further only; code then looks for a public contact address. edge never sends an email. |
| Researcher | A bounded loop that reads a few whole pages to settle open items, then the checks and rules run again ([decision 0014](docs/decisions/0014-researcher-agent.md)). |

The first seven are CrewAI agents sharing one MCP tool server; the Researcher is a LangGraph loop. All run inside a LangGraph workflow with a checkpointed approval step.

## Run it locally
Requirements: Python 3.13, Node.js 22, Git. Keys are free tiers: Gemini ([AI Studio](https://aistudio.google.com/app/apikey)), Serper ([serper.dev](https://serper.dev/)), optionally Groq and a Zoho client.

```bash
python -m venv .venv            # Windows: .venv\Scripts\activate   else: source .venv/bin/activate
pip install -r requirements-dev.txt -c constraints.txt   # includes requirements.txt
cp .env.example .env            # fill in the keys; never commit .env
python api.py                   # API on http://localhost:5000
cd frontend && npm ci && npm run dev   # UI on http://localhost:5173
```

Checks (also run in CI on SQLite and Postgres): `pytest -q`, `ruff check . && ruff format --check .`, `cd frontend && npm run build`. Unit tests never call Gemini, Groq, Serper or Zoho.

Settings: [docs/configuration.md](docs/configuration.md). API: [docs/api.md](docs/api.md). Hosting: [DEPLOYMENT.md](DEPLOYMENT.md).

### Look at the UI with a copy of your data
This opens the UI on a copy of the local database, with Zoho sending off and new runs blocked, so nothing you click reaches Zoho or starts a run that uses the free quotas (PowerShell, from the repository folder):

```powershell
Copy-Item edge.db edge-ui-check.db          # with the backend stopped; edge.db is never touched
$env:DATABASE_URL = "sqlite:///edge-ui-check.db"
$env:EDGE_CRM_MODE = "off"                  # approving records the decision and sends nothing
$env:EDGE_DAILY_RUN_CAP = "0"               # "Start analysis" answers "today's limit is used up"
$env:EDGE_UPLOADS_ENABLED = "false"         # no uploads, so no document is sent to Gemini's embedding API
$env:EDGE_ACCESS_CODE = "local-ui-check-code"
.venv\Scripts\python api.py
```
In a second terminal: `cd frontend; npm ci; npm run dev`, open http://localhost:5173 and sign in with any name and the code `local-ui-check-code`. Settings in the shell win over `.env`. Decisions made here change only the copy; delete `edge-ui-check.db` when done.

The UI is moving, part by part, to the design approved on 2027-01-01 (decision 0018); the shared pieces (header, icons, loading, failure pages) are done. Plain CSS in `frontend/src/index.css`; Schibsted Grotesk, Newsreader and Outfit through `@fontsource`; icons from `lucide-react`; light theme only. It is laid out for tablets and wider; a phone sees one screen that asks for a bigger one. The final report is an A4 PDF made on the server from saved data (`reportlab`, decision 0022), for signed-in people; the audit log and the error log are printed from the browser ("Save as PDF").

## Measured facts
There is no labelled evaluation, so there are no accuracy claims. From live runs on the free hosts (details and run ids in [docs/live-runs.md](docs/live-runs.md)):
- Five small Groq calls per run word the Result page (decision 0021). Code sets every outcome, tick, number and quote, and checks each line; if a call fails the page shows a plain line made by code. Not yet measured in a live run.
- Gemini calls per complete run since the outcome rules (decision 0012): 9 to 13 in the runs with recorded figures.
- The Researcher has read pages live: in runs 9e8f54a9 and f36ea40d it read 2 pages each and confirmed a finding. In f36ea40d the outcome moved from Insufficient Evidence to Qualify Further (using cached answers). Its calls and credits in those runs are not recorded in the docs yet.
- Cited items that passed verification: every one since numbered-sentence citations (2026-12-24), for example 23 of 23 and 17 of 17; before that 12 of 13 and 11 of 12.
- Run time, start to awaiting approval: 61 to 405 s (the long ones wait on Groq's tokens-per-minute limit). Program memory peak: 325 to 384 MB of 512 MB.
- Backend cold start: 18 s (one measurement).
- Six synthetic prospects, one per rule: 5 matched their intended outcome on the first run, the sixth after a prompt fix. Each ran once, so this shows each rule can fire, not how stable it is.

## Limits
- Free tiers: the backend sleeps when idle and has 512 MB; Gemini, Groq and Serper quotas cap runs per day (`EDGE_DAILY_RUN_CAP`, default 5).
- Untrusted text is wrapped in delimiters and treated as data; this is a mitigation, not tested against real injection attempts.
- Agents do not always follow instructions; the citation check, the review and the cross-check exist for that, and each can miss.
- All measurements come from synthetic prospects, one run each.

## Status
v2 is live as a backend on Render with Neon. Built: the full pipeline, approval, per-push Zoho OAuth, access code, private runs, and every UI screen of the approved design (sign in, runs, new analysis, run in progress, result, decide, send to Zoho, finished, audit log, and the PDFs). **Not done yet:** checking the screens against the design in a browser, the Vercel deployment (`frontend/vercel.json` is written) and the first real Zoho push. See [PLAN.md](PLAN.md).

v1 is archived on tag `v1.0.0` and branch `release/v1.x`, not deployed or maintained ([known limitations](docs/v1-known-limitations.md)).

Licence: [MIT](LICENSE).
