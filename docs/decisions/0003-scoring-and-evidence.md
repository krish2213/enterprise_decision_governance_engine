# 0003 — Scoring: typed rules, embeddings only for demand fit, verified evidence

**Decision.**
- `target_priority_demands` (weight 0.4) is the only embedding-based dimension: cosine similarity between the principal's problem domain + services and the client's stated demands.
- Size, financial stability, regulatory constraints, risk and long-term potential use typed fields (`edge/profiles.py`, Pydantic, numbers and enums) and explicit rules (`edge/rules.py`). Tables (e.g. financial `strong=1.0, stable=0.75, stressed=0.35, distressed=0.0`) are untuned defaults.
- Every claim carries `dimension`, `side`, `source_id` and an exact `quote`, requested in the same structured output as the context (no extra LLM call). Tool outputs are stored per run in `run_sources` with stable ids (`<kind>:<sha256[:12]>`). `edge/evidence.py` normalises whitespace, case and unicode (NFKC + casefold) and checks the quote is a substring of the stored source text. Failures are dropped with a reason (`missing_quote`, `unknown_source`, `quote_not_in_source`).
- A dimension needs at least one verified claim for each side its rule uses (demand, size, regulatory, risk: both; financial, long-term: client); otherwise it is `insufficient_evidence`.
- The Scorer agent's output is recomputed in Python (`score_contexts` on the stored contexts and sources). `reconcile` compares score/status/proceed; the recompute always wins; mismatches are logged, shown as an `override` step, and kept in the run state (`scorer_override`). The review step starts from the recomputed score, not the one the auditor agent passes.
- The run record keeps the evidence summary (`total`, `verified`, `dropped`, `failure_rate`) and the full scoring artifact including dropped claims.

**Limits (state these in the README).** Verification proves the quote exists in the source, not that it supports the claim. Typed values (e.g. `financial_health = strong`) are still chosen by the LLM; only their cited quote is checked.

**Alternatives rejected.** A second LLM call to judge claims (costs quota; not deterministic). Fuzzy matching of quotes (would accept paraphrases). Keeping embeddings for every dimension (numbers and enums compare poorly as text).

**Prompts.** Demo-domain examples and upward-leaning wording were removed (`tests/test_prompts.py` guards a list of phrases). The reviewer is asked to check both directions.
