# CI

Workflow: `.github/workflows/ci.yml`. It runs on every pull request to `main` and every push to `main`. It needs no secrets and makes no live LLM, search or CRM calls.

## What runs

| Check (job name) | What it does |
|---|---|
| `Python (lint and tests)` | Python 3.13 on Ubuntu. `pip install -r requirements-dev.txt -c constraints.txt`, `pip check`, `ruff check .`, `ruff format --check .`, then `pytest -q` twice: on SQLite, and on Postgres 17 (a service container, through `EDGE_TEST_DATABASE_URL`). Tests use fakes and dummy values. |
| `Frontend (build)` | Node 22. `npm ci` and `npm run build` in `frontend/`. |
| `Secret scan (gitleaks)` | gitleaks over the full git history. A finding fails the job. Add a `.gitleaksignore` entry only for a confirmed false positive; for a real key, rotate the key. |

Dependabot opens no pull requests: `.github/dependabot.yml` sets `open-pull-requests-limit: 0` for pip, npm and GitHub Actions. Upgrade dependencies by hand on their own branch with a test run (CLAUDE.md rule 3). `mcp`, `crewai`, `mcpadapt` and `google-genai` move only by hand, with a test run and a live run (rule 4). Security-update pull requests are a repository setting (Settings → Code security) and are kept off there too; alerts stay on.

## Not covered
- Live behaviour: Gemini, Groq, Serper and Zoho are never called. Live runs are manual (`scripts/remote_run.py`, `scripts/smoke_live.py`).
- Deployment and releases: Render deploys `main` itself; there is no release pipeline.
- Frontend tests and lint: there are none; only the build is checked.
- Windows and macOS: CI runs on Ubuntu only. Local development is on Windows.

## Open
- **Pin actions by commit SHA** (the TODO at the top of `ci.yml`). They are pinned by major tag today.
- **gitleaks licence:** `gitleaks-action` is free for repositories owned by a personal account; an organisation-owned repository needs a free `GITLEAKS_LICENSE` key. Re-check the action's README if the repository moves.
- **`constraints.txt`** is generated on Windows. A pin bump in `requirements.txt` needs the matching line in `constraints.txt`, or the install step fails.

## Making the checks required
1. Repository **Settings → Rules → Rulesets → New branch ruleset**, named `main`, enforcement *Active*, targeting the default branch.
2. Turn on **Require a pull request before merging** (required approvals 0 while there is one maintainer).
3. Turn on **Require status checks to pass** with `Python (lint and tests)`, `Frontend (build)` and `Secret scan (gitleaks)`.
4. Keep **Block force pushes** and **Restrict deletions** on.
