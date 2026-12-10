# API changes (backend v2 vs the current frontend)

The frontend was not edited in this session. Existing calls keep working; the
changes below are additive unless marked **changed**.

| Endpoint | Change |
|---|---|
| `POST /api/run` | Response adds `run_id` and `client_documents` (number of staged uploads attached). Accepts optional `upload_ids: [string]`. 409 response adds `run_id` of the active run. Only one run may be active at a time (as before). |
| `GET /api/status/<org_name>` | Same keys as before, now for the **latest run of that org** read from the database. Adds `run_id`, `status` (`queued`/`running`/`completed`/`failed`) and `review_status` (`completed`/`failed`/null). `current_stage` is still `initializing`/`complete`/`failed`. Unknown org returns the same shape with empty values (was: also empty values). |
| `GET /api/runs/<run_id>` | **New.** Same payload as status, for one run. 404 if unknown. |
| `POST /api/upload/client` | **Changed behaviour.** The file is staged, not indexed into a shared store. It is attached to the next `/api/run` (or the run that lists its `upload_id`) and indexed into that run's own collection only. Response adds `upload_id`; `filename` is the sanitised name. Rejects non-PDF/TXT with 400. |
| `POST /api/upload/principal` | Same. Re-uploading no longer duplicates chunks. |
| `GET /api/download/<file>` | Same file names (`report_<org>.json`, `steps_<org>.jsonl`, ...), now served from the database for the org's latest run; optional `?run_id=`. **Changed:** the error file is `errors_<org>.json` (was the global `error_log.json`); `pipeline_output.files.errors` already points to the new name. |
| `GET /api/outreach/<org>` | Same, from the latest run. |
| `pipeline_output.scores` | Adds `scoring_status` and `review_status`. `adjustment_note` is now always the review's own text (no generic fallback). `delta` may be `null`. |
| `pipeline_output.lead.score` / `scores.*_score` | **May be `null`** when no dimension had usable evidence (`insufficient_evidence`). The rating is then `"Insufficient evidence"`. The current frontend may display this oddly; the v2 UI must handle it. |
| `reasoning_breakdown.<dim>` | Adds `status` (`scored`/`insufficient_evidence`/`failed`); `cosine_similarity` and `weighted_score` are `null` for non-scored dimensions. |
| Failed review | A failed review now **fails the run**: `is_failed: true`, `error_message` starts with `Review step failed:`, `partial_output.review_status = "failed"` and `review_error` set. Before, it was reported as "no adjustments were warranted". |
