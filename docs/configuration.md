# Configuration

Every environment variable EDGE v2 reads. `.env.example` lists the variables you set yourself; this page also covers internal ones.

**How values are loaded.** `api.py` and `main.py` load a `.env` file from the repo root with python-dotenv. The MCP tool server does not: it gets its settings from the pipeline (`edge/tool_env.py`), as on Render. Variables already set in the environment take precedence over `.env`. `scripts/smoke_live.py` forces `EDGE_CRM_MODE=off`.

**Rules.**
- Never commit a real `.env`. Production secrets belong in the host's secret store.

**Checks** (`tests/test_config.py`).
- Every variable the code reads is listed on this page. The test scans all upper-snake-case strings in the app code; the few that are not environment variables are excluded in `tests/env_names.py`.
- Every variable in `.env.example` is listed here, and every non-internal variable listed here is in `.env.example`.

**Missing required settings.** `config.check_required()` raises one error naming every missing required variable. It counts blank values as missing and shows names only, never values. Zoho credentials count as required only when `EDGE_CRM_MODE=zoho`. It runs at API startup (the API exits with the message), at the start of every pipeline run (the run fails with the message before any agent starts), and in `scripts/smoke_live.py` before anything else.

**Columns.**
- **Required:** *yes*, *conditional* (required only in the stated case), *optional* or *internal*. Internal variables are set by the app itself or are library switches; do not set them in `.env`.
- **Default:** the value used when the variable is unset. A dash means there is no default.

## Required

| Name | Required | Default | Example | What it does | Read by | Notes |
|---|---|---|---|---|---|---|
| `GEMINI_API_KEY` | yes | — | `your_gemini_api_key_here` | API key for the LLM used by all 7 agents. | `config.py` (`gemini_api_key`); `scripts/smoke_live.py` (reports set/missing only) | Single LLM provider: Gemini free tier. Free-tier limits are per project; use a separate key for any public deployment. |
| `GEMINI_MODEL` | yes | — | `gemini-3.5-flash-lite` | Model ID for all 7 agents. | `config.py` (`gemini_model`) | Current Flash-Lite model ID per Google's docs (owner-confirmed 2026-12-21). The code has no default; the value must be set. Must start with `gemini-`, `gemma-` or `learnlm-`; a `gemini/` prefix is optional and added if missing. Other names are rejected at startup, because CrewAI (1.11 and 1.15.54) sends them to LiteLLM (not installed) or, for a bare `gemini-x`, to its OpenAI provider. This model ignores temperature, top-K and top-P (see BLOCKERS B12). |
| `GEMINI_EMBED_MODEL` | yes | — | `gemini-embedding-001` | Embedding model for demand-to-service fit and document retrieval. | `config.py` (`gemini_embed_model`), `edge/embeddings.py` | Text-only Gemini embedding model per Google's docs (owner, 2026-12-21; `gemini-embedding-2` is the multimodal one). No default in code. Must start with `gemini-`; a `models/` prefix is dropped. Vectors are requested at 768 dimensions, cached in the database, and every request is counted per run under provider `gemini_embed`, node `embedding` (separate from the Flash-Lite daily budget; its free limits are not checked yet, see BLOCKERS B16). |
| `SERPER_API_KEY` | yes | — | `your_serper_api_key_here` | API key for web search and news (Serper). | `edge/search.py` (`SerperClient`); `scripts/smoke_live.py` (reports set/missing only) | Serper gives 2,500 free credits once, not monthly. Responses are cached in the database and credits are logged per run. News endpoint and credit cost: see BLOCKERS B7. |

## Optional

| Name | Required | Default | Example | What it does | Read by | Notes |
|---|---|---|---|---|---|---|
| `EDGE_LLM_DAILY_LIMIT` | optional | `20` | `20` | Daily LLM call budget for this project's key. | `edge/llm_budget.py` (`config_from_env`) | **Must be set from the AI Studio rate-limit page** (aistudio.google.com, project of the key, "Rate limits by model": the RPD value for `GEMINI_MODEL`); leave a little headroom for requests EDGE does not see. Record the value and date. The default 20 is the most conservative figure in CLAUDE.md and is below one run's `EDGE_LLM_MIN_CALLS_PER_RUN`, so with the default no run starts: `/api/run` answers 503 naming this setting. The quota day starts at midnight America/Los_Angeles (Google's reset time, owner-confirmed 2026-12-21). |
| `EDGE_LLM_SAFETY_MARGIN` | optional | `2` | `2` | Calls kept in reserve. | `edge/llm_budget.py` | The run stops cleanly when this many calls or fewer remain. |
| `EDGE_LLM_MIN_CALLS_PER_RUN` | optional | `25` | `25` | Calls a run needs before it may start. | `edge/llm_budget.py` | `/api/run` (and `scripts/smoke_live.py`) refuse to start a run unless this many calls are left after the safety margin (`remaining − margin ≥ min`); the API answers 429. 25 = 19 calls measured for a complete run (run 2d376f15, 2026-12-21: Gemini calls in the run's `usage` field) plus a margin of 6 (about 30%) for retries and extra tool-call turns. Re-measure after prompt or agent changes (`python scripts/export_run.py <run_id>` shows calls per stage). |
| `EDGE_LLM_RPM_LIMIT` | optional | `15` | `15` | Most LLM requests started in any 60 seconds. | `edge/llm_budget.py` (`_throttle`) | AI Studio showed 15 requests per minute for `gemini-3.5-flash-lite` on this project (2026-12-21). A run waits instead of hitting Google's per-minute limit; cached replies do not count. `0` turns the limiter off. Applies per process (one run at a time). |
| `EDGE_TOOL_TIMEOUT_SECONDS` | optional | `120` | `120` | Time limit for each agent tool call, in seconds. | `edge/tool_limits.py` (`tool_timeout_seconds`) | A tool that does not answer in time fails the run with a clear error instead of waiting forever. Allow for the tool server's cold start: about 45 s on the dev machine (2026-12-21). |
| `EDGE_REVIEW_DEBATE` | optional | `on` | `on` | Runs the review's Advocate/Skeptic debate (`on`) or skips it (`off`). | `config.py` (`review_debate_enabled`) | `off` is for an ablation: no Advocate/Skeptic calls, no adjustment, and the run records `review_status = disabled` (shown as not reviewed, never as "no adjustments"). Any other value fails the run with a clear error. |
| `EDGE_FULL_READ_CHARS` | optional | `12000` | `12000` | Documents up to this many characters in total (the principal's, or one run's uploads) are given to the agents whole; longer ones use retrieval. | `config.py` (`full_read_chars`) | Read by the tool server (`rag/doc_retriever.py`). A full read needs no embedding call. Whole number, 0 or more; 0 always uses retrieval. Decision 0012. |
| `EDGE_REVIEW_MAX_CHANGE` | optional | `0.10` | `0.10` | Most the review may move one dimension score (0 to 1). | `config.py` (`review_max_change`) | Applied by the Python arbiter (`edge/review.py`) per dimension, on the dimension's own 0-1 score, so the overall score moves by at most this much in total. Must be from 0 to 1. |
| `DATABASE_URL` | optional | `sqlite:///edge.db` | `sqlite:///edge.db` | Database for runs, steps, sources, cache and usage. | `edge/db.py` (`database_url`); passed to the tool server by `main.py` | SQLite by default, in WAL mode. Postgres support comes later. Relative SQLite paths resolve against the repo root, so the API and the tool server open the same file. |
| `EDGE_RETENTION_DAYS` | optional | `7` | `7` | Days to keep per-run client documents and vector stores. | `api.py` (`_retention_days`) | Older per-run folders are deleted when the API starts. |
| `EDGE_DATA_DIR` | optional | repo folder | *(empty)* | Root folder for per-run files (uploads, per-run vector stores). | `edge/files.py` (`data_root`); passed to the tool server by `main.py` | Defaults to the repo folder. |
| `EDGE_ACCESS_CODE` | optional (no actions without it) | — (unset) | empty | Access code for every action that changes something: start a run, uploads, principal setup, approve, reject, Zoho connect, downloads and outreach. Sent as the `X-Edge-Access` header. | `edge/access.py` | Deny by default: unset or shorter than 12 characters refuses every action (503); reading past runs still works. Compared in constant time. A secret: host secret store only. |
| `EDGE_ACCESS_MAX_FAILURES` | optional | `5` | `5` | Wrong codes allowed per client IP within the window. | `edge/access.py` | Then the IP gets 429, even with the right code, until the window passes. A missing code is not counted. In memory (one process). |
| `EDGE_ACCESS_WINDOW_SECONDS` | optional | `900` | `900` | Window for counting wrong codes. | `edge/access.py` | |
| `EDGE_TRUSTED_PROXIES` | optional | `0` | `0` | Number of proxies that append the client address to `X-Forwarded-For`. | `edge/access.py` (`client_ip`) | `0` uses the socket address. Behind Vercel and Render it is expected to be `2`: confirm in the deploy spike (Phase E1); a wrong value makes the per-IP limit apply to the proxy or to a spoofable value. |
| `EDGE_DAILY_RUN_CAP` | optional | `5` | `5` | Runs that may start per quota day (midnight Pacific). | `api.py` (`_daily_run_cap`) | `POST /api/run` returns 429 when reached. Counts every run created that day, failed ones included. |
| `EDGE_CORS_ORIGINS` | optional | `http://localhost:5173,http://127.0.0.1:5173` | `http://localhost:5173` | CORS allowlist for `/api/*`, comma-separated. | `api.py` (`_cors_origins`) | The Vite dev proxy is same-origin, so local development works with the default. |
| `EDGE_UPLOADS_ENABLED` | optional | `true` | `true` | Turns both upload endpoints on or off. | `edge/files.py` (`uploads_enabled`) | Set to `false` on public deployments. When `false`, both endpoints return 403. Accepted true values: `1`, `true`, `yes`. |
| `EDGE_MAX_UPLOAD_MB` | optional | `5` | `5` | Maximum upload size in MB. | `edge/files.py` (`max_upload_bytes`) | Only PDF and TXT are accepted, and content is checked: a PDF must parse with readable text, a TXT must be UTF-8 without NUL bytes. |
| `EDGE_LOG_LEVEL` | optional | `INFO` | `INFO` | Level for the JSON logs. | `edge/logging_setup.py` (`configure_logging`) | Values: `DEBUG`, `INFO`, `WARNING`, `ERROR`. Logs go to stderr; key-like values are redacted. Applies to EDGE's own loggers; noisy libraries (AutoGen, HTTP clients, MCP, Chroma, ...; `NOISY_LOGGERS`) log at `WARNING` or this level, whichever is stricter. |
| `EDGE_GIT_SHA` | optional | — | `abc1234` | Git commit returned by `GET /api/version`. | `api.py` (`version`) | Set by the build. Shown as `null` when unset. |
| `EDGE_CRM_MODE` | optional | `off` | `off` | What happens after a human approves: `off` records the decision and pushes nothing; `zoho` asks the approver to log in to Zoho CRM (India) and pushes the lead with that one token. | `edge/crm.py` (`crm_mode`), `edge/graph.py`, `config.py`; set to `off` by `scripts/smoke_live.py` | Other values (including the old `mock`) are an error. The mock adapter is a test fake only. |
| `ZOHO_CLIENT_ID` | conditional (if `EDGE_CRM_MODE=zoho`) | — | `your_zoho_client_id_here` | Zoho OAuth client ID (server-based client in the India API Console). | `edge/crm.py` (`ZohoOAuth`) | Used only when `EDGE_CRM_MODE=zoho`. India data centre only (`accounts.zoho.in`, `www.zohoapis.in`). |
| `ZOHO_CLIENT_SECRET` | conditional (if `EDGE_CRM_MODE=zoho`) | — | `your_zoho_client_secret_here` | Zoho OAuth client secret. | `edge/crm.py` (`ZohoOAuth`) | Used only when `EDGE_CRM_MODE=zoho`. A secret: host secret store only. |
| `ZOHO_REDIRECT_URI` | conditional (if `EDGE_CRM_MODE=zoho`) | — | `http://localhost:5173/api/crm/zoho/callback` | Where Zoho sends the approver back after login. | `edge/crm.py` (`ZohoOAuth`) | Must match the client's redirect URI exactly. Production: `https://edge-business.vercel.app/api/crm/zoho/callback` (the Vercel `/api` rewrite reaches the backend, so the callback is same-origin). |
| `ZOHO_CUSTOM_FIELDS` | optional | `off` | `off` | `on` also writes the custom Lead fields `EDGE_Score`, `EDGE_Verdict` and `EDGE_Run_ID`. | `edge/crm.py` (`custom_fields_enabled`) | Create the fields in Zoho first (BLOCKERS B6). Score, verdict and run id are always in the lead's Description. `ZOHO_REFRESH_TOKEN` and `ZOHO_REGION` were removed in Phase D: no refresh token is stored, and the region is India only. |

## Internal

Set by the app or the tests, or read by libraries. Do not put these in `.env`.

| Name | Required | Default | Example | What it does | Read by | Notes |
|---|---|---|---|---|---|---|
| `PORT` | internal (set by the host) | `5000` | `10000` | Port `python -m edge.serve` listens on. | `edge/serve.py` | Set by Render; leave unset locally. |
| `EDGE_RUN_ID` | internal | — | `f9c82e3b…` | Run ID inside the tool server. | Set by `main.py` for the tool server; read by `edge/search.py`, `edge/sources.py`, `error_handler.py`, `edge/embeddings.py`, `rag/doc_retriever.py` | Lets the tool server store sources, errors, Serper and embedding usage under the right run, and limits client-document retrieval to this run's chunks. |
| `ANONYMIZED_TELEMETRY` | internal (library switch) | — | `False` | Chroma's telemetry switch. | Read by chromadb, which CrewAI may load (EDGE no longer uses Chroma) | Set to `False` by `tests/conftest.py` so tests make no telemetry calls. |
