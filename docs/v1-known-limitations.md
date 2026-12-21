# v1 known limitations

v1 is archived on tag `v1.0.0` and branch `release/v1.x`. It is kept as the evaluation baseline and is not deployed or maintained. Results from it must be labelled **"v1 code on a newer model"**, because its original model is deprecated.

| Area | Limitation |
|---|---|
| Global state | `api.py` holds one module-level `_pipeline_state` dict, and `main.py` a module-level `_live` dict for hooks. Only one run can be tracked at a time, and a second process or restart loses state. |
| Per-org files | Runs write `state_<org>.json`, `steps_<org>.jsonl`, `pipeline_<org>.json`, `report_<org>.json`, `zoho_<org>.json`, `outreach_<org>.json` and `toollog_<org>.jsonl` into the repo root. Two runs for the same org overwrite each other; the org name is used directly in file names. |
| Shared client documents | Uploaded client documents go to one shared folder (`data/target_client_docs`) and one shared Chroma collection. Documents from earlier prospects leak into later runs, and re-uploading a file adds duplicate chunks. |
| Error log | `error_handler.log_error` rewrites a single `error_log.json` with no lock, and swallows its own write failures (`except Exception: pass`). Concurrent writes can lose entries. |
| Deprecated model | Agents use `gemini-2.5-flash`, hard-coded in `main.py`, with six separate `GEMINI_API_KEY_n` variables. |
| Review step | The "debate" is a single AutoGen Reviewer agent on Groq (`llama-3.1-8b-instant`) followed by Python rescoring. There is no second debater. If the reviewer call fails with a non-rate-limit error, the error is logged and the step returns "no adjustments were warranted", which reads as a successful review. |
| Review prompt bias | The reviewer's task prompt asks whether the score "reflects the massive scale opportunity" and to look for underweighted dimensions, which leans upward. |
| Missing data | In `calculate_relevance_score`, a dimension with missing text gets a fixed similarity of 0.30 instead of being marked as missing. |
| Scoring | All six dimensions use embedding cosine similarity between free-text fields, including size and financial fields that are numeric in nature. The Scorer agent is asked to copy the tool output; its output is not recomputed or checked. |
| Evidence | No claim is linked to a source or quote. |
| News | Uses NewsAPI, whose free plan is limited to development use. The code reads `NEWS_API_KEY` while `.env.example` names `NEWSAPI_KEY`. |
| CRM | Zoho token URL is hard-coded to `accounts.zoho.in`; `ZOHO_BASE_URL` is read but not in `.env.example`; the `Rating` picklist is reused to carry a score band; every run creates a new lead (no duplicate check); a fresh token is fetched on every push; the push happens automatically, with no human approval. |
| API | CORS allows all origins; no upload size limit; no request IDs or structured logs; no `/healthz` or `/api/version`. |
| Evaluation | No labelled evaluation set and no measured accuracy. |
| Tests | One script (`test_autogen.py`) that calls a live API; no offline unit tests. |
| Dependencies | `requirements.txt` is a full `pip freeze` (UTF-16 encoded) including Windows-only (`pywin32`) and unused packages. |
