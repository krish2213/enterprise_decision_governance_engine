# CI

Workflow: `.github/workflows/ci.yml`. It runs on every pull request to `main` and every push to `main`. It needs no secrets and makes no live LLM, search or CRM calls.

## What runs

| Check (job name) | What it does |
|---|---|
| `Python (lint and tests)` | Python 3.13 on Ubuntu. `pip install -r requirements-dev.txt -c constraints.txt`, `pip check`, `ruff check .`, `ruff format --check .`, `pytest -q`. Tests use fakes and dummy values; Hugging Face is forced offline. |
| `Frontend (build)` | Node 20. `npm ci` and `npm run build` in `frontend/`. |
| `Secret scan (gitleaks)` | gitleaks over the full git history. |

Dependabot opens no pull requests: `.github/dependabot.yml` sets `open-pull-requests-limit: 0` for pip, npm and GitHub Actions. Upgrade dependencies by hand on their own branch with a test run (CLAUDE.md rule 3). Raising the limit turns grouped minor and patch updates back on (majors stay excluded). Security-update PRs are a repository setting (Settings → Code security → Dependabot security updates) and must be off there as well; Dependabot alerts can stay on, since they notify without opening PRs. It never proposes `mcp`, `crewai`, `mcpadapt` or `google-genai`: CLAUDE.md rule 4 says to upgrade those by hand, with a test run and a live run.

## Not covered
- Live behaviour: Gemini, Serper and Zoho are never called. The live smoke test (`scripts/smoke_live.py`) stays manual.
- Evaluation against owner-written labels (Phase 4; the labels do not exist yet).
- Postgres, Docker images, deployment and releases (later phases).
- Frontend tests and lint (there are none); only the build is checked.
- Windows and macOS: CI runs on Ubuntu only. Local development is on Windows.

## Known risks before the first run
These were not verified, because GitHub Actions cannot run from the development machine:
- **Linux has never been tested.** `constraints.txt` was generated on Windows. On Linux pip also installs packages it does not list (for example the CUDA libraries that the default `torch` wheel pulls in), unpinned, and the install is large and slow.
- **The frontend build was not run locally** for this change (`npm` is blocked in the local agent settings), and `npm ci` needs `package-lock.json` to match `package.json`.
- **gitleaks licence:** gitleaks itself is MIT. The `gitleaks-action` is free for repositories owned by a personal account; an organisation-owned repository needs a free `GITLEAKS_LICENSE` key from gitleaks.io. This was not re-checked against the action's current README (no network access when it was written); confirm before relying on it. A finding fails the job. Add a `.gitleaksignore` entry only for a confirmed false positive, never for a real key: rotate the key instead.
- **Dependabot and `constraints.txt`:** an update PR may bump a pin in `requirements.txt` without the matching line in `constraints.txt`. The install step then fails on the conflict. Fix it in the PR by regenerating `constraints.txt` from a fresh venv.

## Making the checks required (after the first green run)
GitHub only offers a check in a ruleset after it has run at least once, so do this after one green run on a pull request:

1. Repository **Settings → Rules → Rulesets → New ruleset → New branch ruleset**.
2. Name it `main`, set **Enforcement status** to *Active*, and under **Target branches** add the default branch.
3. Turn on **Require a pull request before merging**. As the only maintainer, leave *required approvals* at 0: you cannot approve your own pull request. Turn on *Require review from Code Owners* only once there is a second maintainer.
4. Turn on **Require status checks to pass**, and add `Python (lint and tests)`, `Frontend (build)` and `Secret scan (gitleaks)`. Optionally turn on *Require branches to be up to date before merging*.
5. Keep **Block force pushes** and **Restrict deletions** on.
6. Save. Then pin the workflow's actions by commit SHA (see the TODO in `ci.yml`); Dependabot keeps them current.
