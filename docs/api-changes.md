# API changes (backend v2 vs the current frontend)

The frontend was not edited in this session. Existing calls keep working; the
changes below are additive unless marked **changed**.

| Endpoint | Change |
|---|---|
| `POST /api/run` | Response adds `run_id` and `client_documents` (number of staged uploads attached). Accepts optional `upload_ids: [string]`. 409 response adds `run_id` of the active run. Only one run may be active at a time (as before). |
| `GET /api/status/<org_name>` | Same keys as before, now for the **latest run of that org** read from the database. Adds `run_id`, `status` (`queued`/`running`/`completed`/`failed`) and `review_status` (`completed`/`failed`/null). `current_stage` is still `initializing`/`complete`/`failed`. Unknown org returns the same shape with empty values (was: also empty values). |
| `GET /api/runs/<run_id>` | **New.** Same payload as status, for one run. 404 if unknown. |
| Run status (Phase C) | **Changed.** A finished analysis ends in `awaiting_approval`, not `completed`; nothing is pushed to the CRM until a human approves. `status` may be `awaiting_approval`, `completed` (approved; CRM push done or failed) or `rejected`. `is_complete` is true for all three. Status payloads add `awaiting_approval` (bool), `decision` (`decision`, `actor`, `reason`, `score`, `verdict`, `created_at`, or null) and `audit` (list of `event`, `actor`, `detail`, `created_at`). `pipeline_output.crm.status` is `awaiting_approval`, then `success`/`failed` after approval or `rejected`; `pipeline_output` adds `classification`. |
| `POST /api/runs/<run_id>/approve` | **New.** Body `{"actor": "...", "reason": "..."}` (actor 1–100 characters; reason optional). Records the decision, resumes the workflow and pushes the lead to the CRM. 200 `{"success": true, "run_id", "decision", "status", "crm": {...}}`; 400 invalid input; 404 unknown run; 409 not awaiting approval (failed, running or already decided). |
| `POST /api/runs/<run_id>/reject` | **New.** Same as approve, but `reason` is required; ends the run as `rejected` with no CRM push. |
| `POST /api/upload/client` | **Changed behaviour.** The file is staged, not indexed into a shared store. It is attached to the next `/api/run` (or the run that lists its `upload_id`) and indexed into that run's own collection only. Response adds `upload_id`; `filename` is the sanitised name. Rejects non-PDF/TXT with 400. |
| `POST /api/upload/principal` | Same. Re-uploading no longer duplicates chunks. |
| `GET /api/download/<file>` | Same file names (`report_<org>.json`, `steps_<org>.jsonl`, ...), now served from the database for the org's latest run; optional `?run_id=`. **Changed:** the error file is `errors_<org>.json` (was the global `error_log.json`); `pipeline_output.files.errors` already points to the new name. |
| `GET /api/outreach/<org>` | Same, from the latest run. |
| `pipeline_output.scores` | Adds `scoring_status` and `review_status`. `adjustment_note` is now always the review's own text (no generic fallback). `delta` may be `null`. |
| `pipeline_output.lead.score` / `scores.*_score` | **May be `null`** when no dimension had usable evidence (`insufficient_evidence`). The rating is then `"Insufficient evidence"`. The current frontend may display this oddly; the v2 UI must handle it. |
| `reasoning_breakdown.<dim>` | Adds `status` (`scored`/`insufficient_evidence`/`failed`); `cosine_similarity` and `weighted_score` are `null` for non-scored dimensions. |
| Failed review | A failed review now **fails the run**: `is_failed: true`, `error_message` starts with `Review step failed:`, `partial_output.review_status = "failed"` and `review_error` set. Before, it was reported as "no adjustments were warranted". |
| Review step (Phase 5a) | `review_status` may now also be `disabled` (`EDGE_REVIEW_DEBATE=off`: not reviewed, score unchanged) or `skipped` (score is `insufficient_evidence`: nothing to review); both complete the run and must be shown as *not reviewed*, not as "no adjustments". `pipeline_output.scores` adds `review_debate` (`on`/`off`). The full review result (accepted and rejected findings with reasons, adjustments with before/after and cited `source_ids`, contested dimensions) is stored per run as the `review` artifact and downloadable as `review_<org>.json`. Run usage gains the nodes `advocate` and `skeptic`; the `groq` provider no longer appears. |
| CORS | **Changed.** Only origins in `EDGE_CORS_ORIGINS` (default `http://localhost:5173,http://127.0.0.1:5173`) get CORS headers on `/api/*`. The Vite dev proxy is same-origin, so the current frontend is unaffected in dev. |
| Uploads | **Changed.** Both upload endpoints check content against the extension (`%PDF-` header for PDF; UTF-8 without NUL bytes for TXT), reject empty files, and enforce `EDGE_MAX_UPLOAD_MB` (default 5; 400 with a message, or 413 JSON if the request body itself is too large). With `EDGE_UPLOADS_ENABLED=false` both return 403. |
| `/api/run` | 400 if `org_name` or `principal_company_name` is over 200 characters or contains control characters. 429 when the daily LLM budget is nearly spent. |
| All responses | Add `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`. |
| `GET /healthz` | **New.** `200 {"status":"ok","database":"ok"}`; `503 {"status":"degraded","database":"error"}` if the database check fails. The legacy `/api/health` is unchanged. |
| `GET /api/version` | **New.** `{"version": "2.0.0.dev0", "git_sha": <EDGE_GIT_SHA or null>}`. |
| All responses | Add `X-Request-ID`: the client's value if it matches `[A-Za-z0-9._-]{1,64}`, otherwise a generated 32-char hex id. |
| PDF uploads | **Changed.** Both upload endpoints parse PDFs with `pypdf` at upload time. An unreadable, encrypted, page-less or text-less (scanned) PDF returns 400 with a message starting `Invalid file:`; a bad client PDF is no longer staged and then fails the next run. |
