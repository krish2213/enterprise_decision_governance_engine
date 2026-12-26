# 0015: Runs are private by default

Date: 2026-12-26. Owner's decision.

## Choice
Every run is private unless someone with the access code marks it as a **public sample**.
This includes every run made before the setting existed. Without the code, a visitor sees
only public samples. They get the full result, including quotes from uploaded documents
and the outreach drafts. They never see approver names or emails, error context or whole
uploaded files. A private run answers exactly like a run that does not exist (the same
404), so its company name is never revealed. Visitors can never start, approve, reject,
override, push or change the setting.

The setting is stored as a run artifact (`kind = "visibility"`, `{"public_sample": true}`).
A run without one is private.

## Why
A visitor without the code could open any run, and with it quotes and surrounding text
from client documents (seen in run f10b479e). The owner chose not to redact piece by
piece: redaction has to be right in every field and every future field, while a private
default fails closed.

## How it is checked
Each route was reviewed for the same leak:
- `/api/status/<org>` served any company's latest run without the code. It now serves
  only public samples to visitors.
- `/api/health` named the company being analysed. It now does so only with the code.
- Read routes used to ignore wrong codes. They now count them, so private runs cannot
  be found by guessing codes.

## Alternatives rejected
- **Redact client-document text for visitors.** This is fragile: quotes, excerpts,
  cross-check contexts, review challenges and report summaries all carry it. It also
  still reveals which companies were analysed.
- **A new `runs.public_sample` column.** Startup runs `alembic upgrade head`. A database
  at a revision that main does not know stops main from starting, so rolling back would
  need a manual downgrade first. The artifact needs no schema change. Main ignores it, and
  rolling back is a redeploy.
- **Everything behind the code.** This would leave the public site with nothing to show.

## Rollback
Redeploy main. The `visibility` rows stay in `run_artifacts` and main ignores them, but
main shows every run to visitors again, as before.
