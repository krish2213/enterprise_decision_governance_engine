# 0004 — Review step: Advocate, Skeptic and a deterministic arbiter (Phase 5a)

> **Superseded by [0012](0012-qualification-outcome.md) (2026-12-23, built 2026-12-24/25).** The weighted score, its dimensions and the bounded rescoring described here are removed; this note is kept as history. Runs made under it are labelled "scored with rubric v1".

**Decision.**
- The review is one function, `edge.review.review(company, client, score, verified_claims) -> ReviewResult`. Its only side effects are two LLM calls made through an injected `ask(role, system, user)`. With the same replies it always returns the same result.
- **Advocate** (may only argue `increase`) and **Skeptic** (may only argue `decrease`) are LLM roles with fixed system prompts, one call each, on the same Gemini model and budget as the agents (`edge.llm_budget.budgeted_ask`): counted per node (`advocate`, `skeptic`) and per run, cached, retried with backoff, stopped when the daily budget is nearly spent. They are not CrewAI agents, so the 7 CrewAI roles are unchanged.
- Each finding must cite `source_ids` of claims that passed evidence verification **for the same dimension**. Unverified ids are dropped; a finding with no verified citation is rejected (`no_verified_citation`). Also rejected, with a reason: unknown dimension, wrong direction for the role, `insufficient_evidence` dimension, duplicate, more than 3 per role.
- The **arbiter** (`arbitrate`, plain Python) moves each argued dimension score by at most `EDGE_REVIEW_MAX_CHANGE` (default 0.10), clamped to [0, 1]. A dimension argued both ways is *contested* and unchanged. The score is recombined with scoring's own `combine_dimensions`.
- `max_change` applies to the dimension's own 0–1 score, not to its weighted contribution. The weights sum to 1, so the overall score moves by at most `max_change` in total. The legacy reviewer applied ±0.10 to the weighted value, which for a 0.1-weight dimension could swing it across its whole range. **This is a deliberate change of meaning.**
- Outcomes: `completed`, `disabled` (`EDGE_REVIEW_DEBATE=off`: no calls, no adjustment, for an ablation), `skipped` (score is `insufficient_evidence`: no calls), `failed` (any role error or unparseable reply, scoring failed, or no LLM). `failed` fails the run. The other three let it continue and are stored as such, never as "no adjustments".
- The auditor agent's tool (`edge/review_tool.py`) calls `review()` on inputs the pipeline sets from code: the recomputed score, its verified claims and the parsed contexts. Arguments the agent passes are ignored, and the pipeline reads the tool's `last_result`, never the agent's text. The full result (accepted and rejected findings, adjustments, contested dimensions) is stored as the run's `review` artifact.
- AutoGen, Groq and `GROQ_API_KEY` are removed.

**LLM calls.** +2 Gemini calls per run when the debate runs (more only on retries); 0 when it is off or skipped. The legacy reviewer's 1 Groq call is gone. The auditor agent's own calls are unchanged, but its task context is now the scoring task only.

**Limits.**
- Not run live yet. Whether Flash-Lite returns well-formed findings JSON, and how often its citations pass the checks, is unmeasured. An unparseable reply fails the run, by design.
- A citation proves only that the cited source backs a verified claim for that dimension, not that it supports the finding's argument.
- Each role sees the same prompt and does not see the other's findings (one round, no rebuttal).
- A step of `max_change` is applied whatever the strength of the argument. The step size is not tuned.
- Whether the debate improves agreement with owner-written labels is unknown until the evaluation set exists (Phase 4). Report the result as it is, including a negative one; `EDGE_REVIEW_DEBATE=off` is the ablation.

**Alternatives rejected.** Advocate and Skeptic as CrewAI agents: each would add agent-loop calls and tool plumbing for what is one structured reply. A free-text debate over several rounds: more calls, and harder to check. Letting an LLM choose the size of the change: not deterministic. Keeping the weighted-value step: it did not bound low-weight dimensions.
