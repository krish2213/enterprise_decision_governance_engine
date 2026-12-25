# B2B Compatibility Engine
### AI-Powered B2B Lead Intelligence Platform

> Transform raw prospect data into qualified, actionable B2B opportunities with AI-driven compatibility analysis, intelligent scoring, and personalized outreach strategies.

[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-blue)](https://www.python.org/)
[![React 18](https://img.shields.io/badge/React-18.2.0-61dafb)](https://react.dev/)
[![CrewAI](https://img.shields.io/badge/CrewAI-Multi--Agent-FF6B35)](https://www.crewai.com/)
[![Google Gemini](https://img.shields.io/badge/LLM-Google%20Gemini%202.5%20Flash-4285F4)](https://ai.google.dev/)
[![License](https://img.shields.io/badge/License-MIT-green)](LICENSE)

---

## Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Tech Stack](#tech-stack)
- [System Architecture](#system-architecture)
- [Prerequisites & API Keys](#prerequisites--api-keys)
- [Installation](#installation)
- [Environment Configuration](#environment-configuration)
- [Running the Application](#running-the-application)
- [API Endpoints](#api-endpoints)
- [Project Structure](#project-structure)
- [Deployment](#deployment)
- [FAQs](#faqs)

---

## Overview

B2B Compatibility Engine is an enterprise-grade AI system that automates B2B lead qualification and outreach strategy generation. It leverages **multi-agent AI** (CrewAI), **advanced RAG** (Retrieval-Augmented Generation), and **LLMs** to analyze company data, score compatibility, and generate personalized sales strategies.

**What it does:**

1. Analyzes principal company profiles and target client characteristics
2. Scores compatibility across multiple dimensions (strategic fit, financial alignment, regulatory alignment, etc.)
3. Generates detailed compatibility reports with confidence assessments
4. Creates personalized outreach strategies with multi-step email sequences
5. Integrates with Zoho CRM for seamless lead management
6. Exports professional PDF reports for sales teams

---

## Key Features

| Feature | Description |
|---|---|
| Multi-Agent AI System | 6+ specialized agents: Analyst, Synthesizer, Scorer, Auditor, Presenter, Outreach Strategist |
| Debate & Review | Advocate and Skeptic argue from verified claims; a deterministic Python arbiter applies a bounded change |
| RAG-Enhanced Analysis | Semantic document retrieval with HuggingFace embeddings |
| Intelligent Lead Scoring | Multi-factor compatibility scoring with explainable reasoning |
| Automated Outreach | AI-generated email sequences tailored to decision-maker roles |
| Zoho CRM Integration | Direct lead push with classification: Hot / Warm / Cold / Not Suitable |
| PDF Report Generation | Professional, branded compatibility reports |
| Real-time Execution Tracking | Live dashboard showing agent activity and progress |
| Error Resilience | Graceful handling of rate limits, partial failures, and API errors |
| Web Dashboard | Modern, responsive React interface with real-time updates |

---

## Tech Stack

### Backend

| Component | Technology | Purpose |
|---|---|---|
| Framework | Flask + Flask-CORS | REST API, file upload handling, CORS support |
| Agent Orchestration | CrewAI | Multi-agent workflow management & task execution |
| LLM | Google Gemini 2.5-Flash | Language model inference (sole LLM provider) |
| RAG System | LangChain + Chroma | Document retrieval & semantic search |
| Embeddings | Sentence-Transformers | Text embedding model: all-MiniLM-L6-v2 |
| Vector Store | ChromaDB | Persistent vector database for RAG |
| Data Validation | Pydantic v2 | Type validation & schema enforcement |
| Web Intelligence | Serper API | Web search & factual information retrieval |
| News Sources | NewsAPI.org | News signal acquisition for risk & execution |
| CRM Integration | Zoho CRM v2 API | Lead creation & management |
| MCP Framework | Model Context Protocol | Tool standardization & extensibility |
| Error Handling | Custom error_handler | Rate limit detection, pipeline resilience |

### Frontend

| Component | Technology | Purpose |
|---|---|---|
| Framework | React 18.2.0 | Component-based UI rendering |
| Build Tool | Vite 5.0.0 | Fast module bundling & dev server |
| Styling | Tailwind CSS 3.4.0 | Utility-first CSS framework |
| Charts & Viz | Recharts 2.10.0 | Data visualization & chart components |
| PDF Generation | @react-pdf/renderer 4.3.2 | Native PDF export from React |
| Icons | Lucide React 0.383.0 | SVG icon library |
| HTTP Client | Fetch API | REST communication with backend |

---

## System Architecture

```
┌───────────────────────────────────────────────────────────────────────────────────┐
│                  Frontend  (React 18 + Vite 5)                                    │
│   UploadStep  │  ClientInputStep  │  ExecutionDashboard  │  ResultsDashboard      │
│               │                                                                   │
└───────────────────────────┬───────────────────────────────────────────────────────┘
                            │  REST API
┌───────────────────────────▼─────────────────────────────────────┐
│               Backend  (Flask 3.0 + CORS)                       │
│   Pipeline Orchestrator · State Management · Error Recovery     │
└──────────┬──────────────────────┬──────────────────┬────────────┘
           │                      │                  │
    ┌──────▼───────┐   ┌──────────▼─────────┐  ┌─────▼──────────┐
    │  RAG Layer   │   │  Multi-Agent Core  │  │  Integrations  │
    │  LangChain   │   │  7 CrewAI Agents:  │  │  Serper API    │
    │  ChromaDB    │   │  · Analyst         │  │  NewsAPI       │
    │  HuggingFace │   │  · Collector       │  │  Zoho CRM      │
    │  MiniLM-L6   │   │  · Synthesizer     │  │  MCP Tools     │
    │              │   │  · Scorer          │  └────────────────┘
    │              │   │  · Auditor →       │
    │              │   │    review tool     │
    │              │   │  · Presenter       │
    │              │   │  · Outreach        │
    └──────────────┘   └────────────────────┘

    ┌───────────────────────────────────────────────────────┐
    │  Data Persistence                                     │
    │  data/principal_company_docs/   →  TXT uploads        │
    │  data/target_client_docs/       →  TXT uploads        │
    │  rag/vector_store/              →  ChromaDB indices   │
    │  state_{org}.json               →  Pipeline state     │
    │  report_{org}.json              →  Final report       │
    │  steps_{org}.jsonl              →  Execution log      │
    │  toollog_{org}.jsonl            →  Audit trail        │
    │  error_log.json                 →  Error log          │
    └───────────────────────────────────────────────────────┘
```

### Data Flow

| Step | Stage | Description |
|---|---|---|
| 1 | Upload | Principal company docs → loaded & embedded in ChromaDB |
| 2 | Input | Client context form → serialized to ClientContext schema |
| 3 | Company Analysis | Company Analyst retrieves principal context from RAG |
| 4 | Client Intelligence | Collector calls Serper + NewsAPI for target signals |
| 5 | Synthesis | Synthesizer merges internal docs, web signals, and news |
| 6 | Scoring | Scorer computes 6-dimensional compatibility score |
| 7 | Governance | Auditor runs the review tool: Advocate/Skeptic findings, bounded change by a Python arbiter |
| 8 | Reporting | Presenter generates executive report from finalized data |
| 9 | Outreach | Strategist creates role-specific 3-email sequences |
| 10 | CRM + Export | Push lead to Zoho, generate PDF report, return to UI |

### Agent Roles

| Agent | Role | Responsibilities |
|---|---|---|
| Company Analyst | Principal profile expert | Extract & summarize principal company characteristics |
| Client Data Collector | Research specialist | Gather & structure target client information |
| Client Synthesizer | Context aggregator | Synthesize multi-source client data into unified profile |
| Lead Scorer | Quantitative analyst | Generate initial compatibility scores |
| Senior Auditor | Quality reviewer | Runs the review tool (Advocate, Skeptic, Python arbiter); its result is read from code |
| Report Presenter | Executive communicator | Format findings into executive-ready reports |
| Outreach Strategist | Sales strategist | Design personalized outreach campaigns & email sequences |

---

## v2 status (in progress)

v2 is being rebuilt on `main`-derived branches; v1 is archived on tag `v1.0.0` (see `docs/v1-known-limitations.md`). Done so far (offline, unit-tested; no live run yet):

- **Run storage:** every run is stored in a database (SQLite by default, `DATABASE_URL`) under its own `run_id`; no global pipeline state and no per-org JSON files. Client documents are scoped to one run.
- **Review step (decision 0012, E2 step 6):** after the outcome is decided, an Advocate and a Skeptic (one Gemini call each, through the same budget) may challenge need labels, timing signals and deal-breaker findings, at most 3 each, every challenge citing sentences of a run source. A deterministic Python arbiter accepts a challenge only when its cited sentences exist (code copies the quote); accepted items become *disputed*, and code decides the outcome again: a disputed item cannot count towards Pursue or prove a deal-breaker. The arbiter does not judge whether the quote supports the challenge. The result is stored per run (`review` artifact). `EDGE_REVIEW_DEBATE=off` turns the debate off (status `disabled`, shown as not reviewed). Not yet run live.
- **Failures are visible:** a failed review step fails the run and is shown as failed in the run record and API — it is never reported as "no adjustments". Error messages in the API and run record are one short line with no traceback or file paths (`edge/errors.py`); full tracebacks go to the logs only.
- **Qualification outcome (decision 0012, E2 steps 4–5):** the weighted score is gone. The Synthesizer lists client needs, the Scorer labels each against the principal's services (Direct, Partial, None or Unknown), and code applies six ordered rules to the verified need matrix, deal-breakers (size, mandatory regulation, dated financial distress) and dated timing signals, giving Pursue, Qualify Further, Monitor, Do Not Pursue or Insufficient Evidence with the rule that fired and the open gaps. Agents never set the outcome. Runs made before this keep their score, labelled "scored with rubric v1". A second model (Groq, `openai/gpt-oss-120b`, free plan) then judges each quoted claim and each review challenge with its surrounding sentences, without seeing the outcome; a rejected claim becomes disputed and the outcome is decided again. Pursue needs a Direct match and a timing signal that the cross-check confirmed, so a run is never Pursue when Groq is unavailable. Its verdict is a second model's opinion, not proof. If it cannot run, the run reads "Not cross-checked", never passed (E3; tests with fakes, not yet run live).
- **Evidence verification:** agents see every source as numbered sentences. Each cited item (need, service, fact, limit, timing signal) cites a `source_id` and the numbers of 1 to 3 sentences, and code copies their text from the stored source, so a quote can never be reworded (Phase E2; older runs used a typed quote, checked against the source after normalising whitespace, case and unicode). Items citing a sentence that does not exist, too many sentences, or a source on the wrong side are dropped with the reason, and the share that fail is stored per run. **This proves the quote exists in the source, not that it supports the claim.**
- **Approval (Phase C):** the agents run inside a LangGraph workflow that pauses every finished analysis in `awaiting_approval`, checkpointed in the run database so the pause survives a restart. `POST /api/runs/<id>/approve` records who, when, why and the outcome, then pushes the lead (Zoho `EDGE_Verdict` = outcome, `EDGE_Check_Status`); `/reject` ends the run with no push. Decisions and the CRM result go to an audit log. Not yet run live through the graph; the approve and reject routes are not yet behind the access code (Phase E).
- **CRM (Phase D):** with `EDGE_CRM_MODE=zoho`, approving a run returns a Zoho login link (India data centre, online access). The callback checks a single-use state stored only as a hash, refuses non-India accounts, exchanges the code for one access token, records the Zoho user as the verified approver, upserts the lead by company, and revokes the token. No refresh token or access token is stored anywhere; a failed push can be retried with a new login. `EDGE_CRM_MODE=off` (default) records approvals without pushing. Tested with fake Zoho HTTP only; the first real push is in Phase G.
- **Search and news:** Serper (web and news) behind one adapter, with a database response cache and credits logged per run. The news endpoint is not yet confirmed against Serper's docs.
- **LLM quota:** every LLM call is counted per node and per run (shown in the API `usage` field), responses are cached by a hash of model, prompt and input, retryable errors back off, and a run is refused or stopped when the daily budget (`EDGE_LLM_DAILY_LIMIT`, set it from the AI Studio rate-limit page) is nearly spent. **Measured: a complete run uses 11 Gemini calls** (runs 6c121557 and 95c6e06e, 2026-12-25; for 95c6e06e: context and matching 6, review and approver note 3, report 2; no outreach because the outcome was Monitor; two runs only, so the number may vary). Before decision 0012 a run used 19 (run 2d376f15). A run starts only if `EDGE_LLM_MIN_CALLS_PER_RUN` calls are left: default 16, about 13 for a full run with outreach and a Synthesizer retry plus a margin of 3. EDGE's count matched AI Studio's on an earlier day (18 = 18).
- **Untrusted text:** web, news, uploaded and derived text is wrapped in `<untrusted_data>` delimiters, and every agent is told to treat it as data. This is a mitigation, not a guarantee; it has not been tested against real injection attempts.
- **Access (Phase E):** every action that changes something needs the access code (`X-Edge-Access`), deny by default; wrong codes are rate limited per IP; at most `EDGE_DAILY_RUN_CAP` runs a day. Without the code, visitors can browse real past runs read-only, redacted, with short excerpts around each quoted claim instead of full documents.
- **API safety:** CORS allowlist (`EDGE_CORS_ORIGINS`), upload type and size checks (PDFs are parsed with `pypdf` at upload, so an unreadable, encrypted or text-less PDF is rejected immediately) (`EDGE_MAX_UPLOAD_MB`, `EDGE_UPLOADS_ENABLED`), security headers, one run at a time, a time limit on every agent tool call (`EDGE_TOOL_TIMEOUT_SECONDS`, default 120; a timeout fails the run), `GET /healthz`, `GET /api/version`, JSON logs with request IDs and redaction of key-like values.

**First release direction (redrafted 2026-12-21):** a live, end-to-end MVP: real runs on the deployed site behind an access code, a LangGraph workflow with an approval step, and a real Zoho CRM push (India) after approval, hosted free on Vercel + Render + Neon. There is no labelled evaluation, so this README makes no accuracy or agreement claims; it reports measured facts only. One complete live run so far (2d376f15). Built so far: Zoho OAuth (Phase D), the access code (Phase E) and a backend deploy spike on Render (Phase E1). Built in Phase E2 (offline, tests with fakes; not yet run live as a whole): the qualification outcome that replaces the weighted score (decision 0012). Not built yet: the cross-check and decision aids (Phase E3), the new UI (Phase F) and the public deployment (Phase G). CrewAI is pinned at 1.15.54, `mcp` at 1.30.0 and `mcpadapt` at 0.1.20, the latest releases that pass the tests (hard rule 4; CrewAI 1.15.54 requires `mcp` below 2). `crewai-tools` is not used: EDGE's own small adapter (`edge/mcp_tools.py`) turns the MCP tools into CrewAI tools (decision 0013). Plan: `PLAN.md`; hosting: `DEPLOYMENT.md`; why: `docs/decisions/0005`–`0008`. API changes for the frontend are listed in `docs/api-changes.md`.

---

## Prerequisites & API Keys

**System Requirements:** Python 3.10+ (3.11+ recommended) · Node.js 18+ LTS · Git

**Required API Keys:**

| Service | Used For | Where to Get | Notes |
|---|---|---|---|
| Google Gemini | LLM inference — all 7 agents | [aistudio.google.com](https://aistudio.google.com/app/apikey) | One key (`GEMINI_API_KEY`) and a model name (`GEMINI_MODEL`; documented value `gemini-3.5-flash-lite`). Free-tier daily quotas reset at midnight Pacific time. Free-tier limits are per project. |
| Serper API | Web search (news adapter planned) | [serper.dev](https://serper.dev/) | 2,500 one-time free credits |
| Zoho CRM | Lead push (local only) | [Zoho Dev Console](https://www.zoho.com/crm/developer/docs/v7/oauth-overview.html) | OAuth 2.0 credentials required |

NewsAPI is no longer used (its free plan is development-only).

---

## Installation

### 1 — Clone Repository

```bash
git clone <repo-url>
cd B2B_Agent
```

### 2 — Backend Setup

```bash
python -m venv venv

# macOS/Linux:
source venv/bin/activate

# Windows:
venv\Scripts\activate

pip install -r requirements.txt -c constraints.txt
# for tests and lint:
pip install -r requirements-dev.txt -c constraints.txt
```

`requirements.txt` lists the direct dependencies, pinned exactly. `constraints.txt` pins every package, including transitive ones, as generated from a clean install with Python 3.13.0 on Windows 11. That clean install was tested; installs on Linux or macOS have not been tested yet. A test checks that all three files are UTF-8 and exactly pinned.

Run the offline tests with `pytest -q` and lint with `ruff check . && ruff format --check .`. The same checks, plus the frontend build and a secret scan, run in GitHub Actions on every pull request to `main` (see `docs/ci.md`).

**Live smoke test (manual, uses quota):** `python scripts/smoke_live.py` runs one principal/client pair from `inputs/` (synthetic test documents) through all 7 agents and stops at the approval step (nothing is pushed to a CRM). It refuses to start if another run is active or the daily LLM budget is too low. Before the run it prints the LLM budget for the current quota day, with the next reset in local time (EDGE's own count, this database only) and the 15 requests-per-minute limit; the confirmation question goes to stderr. After the run it prints the final status, the outcome and the rule that fired, review challenges accepted and rejected with reasons, the claim citation pass rate, LLM calls per stage and Serper credits, but never key values. It makes live Gemini and Serper calls, so the tests never run it. The script, the API and the tool server force UTF-8 on their console streams, so redirecting output to a file on Windows no longer fails on CrewAI's emoji (`'charmap' codec can't encode`). CrewAI 1.11 had no setting to turn the emoji off on their own (not rechecked after the 1.15.54 upgrade): its console panels print only when agents run with `verbose=True`, which EDGE keeps for the agent trace.

**Export one run (read-only):** `python scripts/export_run.py <run_id>` prints at most 150 lines of redacted JSON for a stored run: final status, the outcome, rule, deal-breaker checks and gaps, each cited item with kind, id, source_id, verified yes/no and the quote cut to 120 characters, the citation pass rate, review challenges accepted or rejected with the reason (runs scored with rubric v1 print their score and dimensions instead), LLM calls per stage, and short errors. It only reads the database (no migrations, no writes, no network) and never prints keys, tracebacks or long document text.

### 3 — Frontend Setup

```bash
cd frontend
npm install
npm run build   # optional, for production
cd ..
```

---

## Environment Configuration

Copy `.env.example` to `.env` and fill in the required values. Every variable, with its default and notes, is described in [docs/configuration.md](docs/configuration.md). Never commit `.env`.

> **Zoho regions:** use `.in` / `zohoapis.in` for India, `.eu` / `zohoapis.eu` for EU, `.com` / `zohoapis.com` for US.

---

## Running the Application

### Development

**Terminal 1 — Backend:**
```bash
python api.py
# → http://localhost:5000
```

**Terminal 2 — Frontend:**
```bash
cd frontend
npm run dev
# → http://localhost:5173
```

### Production

```bash
cd frontend && npm run build && cd ..

gunicorn --workers 4 --bind 0.0.0.0:5000 --timeout 120 api:app
```

---

## API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/upload/principal` | Upload principal company TXT file |
| `POST` | `/api/upload/client` | Upload client TXT file (optional) |
| `GET` | `/api/check/principal` | Check if principal docs are indexed |
| `POST` | `/api/run` | Start analysis: `{ org_name, principal_company_name }` |
| `GET` | `/api/status/{org_name}` | Poll pipeline status (called every 2s) |
| `GET` | `/api/outreach/{org_name}` | Retrieve outreach strategy draft |
| `GET` | `/api/download/{filename}` | Download generated artifact files |
| `GET` | `/api/health` | Health check (legacy) |
| `GET` | `/api/runs/{run_id}` | Run record by id (v2) |
| `GET` | `/healthz` | Liveness and database check (v2) |
| `GET` | `/api/version` | App version and optional git sha (v2) |

---

## Project Structure

```
B2B_Agent/
│
├── main.py                  # CrewAI pipeline — 7 agent definitions, callbacks, state mgmt
├── api.py                   # Flask REST API — upload, async job queue, status polling
├── mcp_server.py            # MCP tools — RAG retrieval, Serper search/news, scoring
├── model_schemas.py         # Pydantic models — CompanyContext, ClientContext, OutreachReport
├── error_handler.py         # Centralized error handling & rate limit detection
├── requirements.txt
├── edge/                    # v2 core: storage, scoring, evidence, review, budget, CRM, search, logging
├── migrations/              # Alembic migrations
├── tests/                   # offline tests (no live API calls)
├── .env                     # ← create from .env.example; never commit
│
├── rag/
│   ├── doc_loader.py        # Document loading & embedding
│   ├── doc_retriever.py     # Semantic retrieval with cosine similarity
│   └── vector_store/        # ChromaDB persistent indices
│
├── data/
│   ├── principal_company_docs/   # Principal company TXT uploads
│   └── target_client_docs/       # Target client TXT uploads
│
├── frontend/
│   ├── src/
│   │   ├── App.jsx
│   │   └── components/
│   │       ├── UploadStep.jsx
│   │       ├── ClientInputStep.jsx
│   │       ├── ExecutionDashboard.jsx
│   │       ├── ResultsDashboard.jsx
│   │       └── Toast.jsx
│   └── utils/
│       └── pdfGenerator.jsx
│
└── (auto-generated outputs)
    ├── state_{org}.json          # Pipeline state snapshot
    ├── report_{org}.json         # Finalized compatibility report
    ├── steps_{org}.jsonl         # Agent execution timeline
    ├── toollog_{org}.jsonl       # Tool audit log with durations
    ├── outreach_{org}.json       # Generated outreach strategy
    ├── zoho_{org}.json           # CRM push result
    └── error_log.json            # Centralized error log
```

---

## Deployment

Planned for the first release (not deployed yet): frontend on Vercel (`edge-business.vercel.app`), backend on Render's free web service, database on Neon's free Postgres. No Docker is needed locally. Hosts, limits, safeguards and the wake-up behaviour of the free backend are in `DEPLOYMENT.md`.

---

## FAQs

**Can I use fewer than 6 Gemini keys?**
Yes — reuse keys, but you risk hitting the 15 RPM rate limit faster.

**How are documents embedded?**
With Gemini's embedding API (`GEMINI_EMBED_MODEL`, 768-dimensional vectors), stored with their chunks in the run database (decision 0007).

**How long does a full analysis take?**
Typically 6–10 minutes depending on document size and API latency.

**What happens if an agent fails?**
The error is caught, logged to `error_log.json`, and a partial report is saved with whatever data was collected up to that point.

**Can I export the analysis data?**
Yes — JSON report, PDF, and outreach strategy are all downloadable.

**Can I add custom LLM models?**
Yes — modify the `llm()` function in `main.py` to use different models via LiteLLM.

---

*Built with ♥ by Team EDGE*
