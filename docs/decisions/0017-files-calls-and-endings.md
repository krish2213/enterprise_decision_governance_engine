# 0017: Files belong to one analysis, every outside call is recorded, every ending is clean

Date: 2027-01-01. Owner's decision (part 1 of 9 of the new pages, "data first").

## Choice
- **Company files belong to one analysis.** Each upload has a side (company or prospect).
  Each side has its own folder and its own chunks, read only by that run. At least one
  company file is needed to start. "Start again" copies an earlier run's files. Files and
  chunks go after the retention period (`EDGE_RETENTION_DAYS`).
- **Every try of an outside call is one `api_usage` row:** ok, failed or cached, with
  model, start, duration, status and wait. A failed search or page read counts 0 credits.
- **The kind of an AI error comes from Google's status code, quota id and retry time**,
  never from words in the text. Daily limit: no retry, and no new analysis until the quota
  resets. Busy: 5 tries, waiting 5, 10, 20 and 40 s, or Google's own time up to 60 s.
- **One function ends a run** (`SqlRunRepository.end_run`), and only an active run can be
  ended. A failed run stores a reason key from one table (`edge/failures.py`); the
  technical text stays in `run_errors`. One problem is one error row.
- **Stop** takes effect after the current step and ends any wait at once. A stop asked for
  before the end wins. A stopped run has no outcome, report or drafts.

## Why
- Every analysis used to read one shared set of company files, whatever company name was
  typed.
- A daily limit inside the review was reported as a failed review, and a daily limit
  during the email drafts failed an analysis whose result was ready.

## How
- `RunStopped` is a `BaseException`, so the handlers that catch every `Exception` (review,
  cross-check, research, drafts) cannot swallow it.
- While a run is active it writes through `repo.live(run_id)`, which ignores writes after
  the end.
- **CrewAI retries on its own in two places**, both turned off. `max_retry_limit` (default
  2) repeats a whole task. Every provider's `call` is also wrapped to send a 429 up to
  three times, unseen by our counts (`crewai/llms/retry.py`, 1.15.54);
  `edge/llm_budget.py` calls the method underneath. `tests/test_endings.py` checks with a
  real CrewAI agent that 5 tries are 5 requests, so an upgrade that changes this fails.

## Rejected
- Keeping shared company files with an owner field: the same file would still be swapped
  under a finished analysis.
- Killing the worker thread on Stop: it could leave half-written results.
- Filling the new fields for older runs: they stay null, never guessed.
