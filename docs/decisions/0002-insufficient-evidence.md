# 0002 — Missing data is `insufficient_evidence`, not 0.30

**Decision.** In scoring, a dimension whose client text or all principal source texts are missing (`not_available`, empty, `n/a`, ...) is marked `insufficient_evidence` and excluded from the weighted mean. A dimension whose embedding call fails is marked `failed` (also excluded) and the error is logged. The overall result is `insufficient_evidence` (and never `proceed`) when the demand-fit dimension (`target_priority_demands`) is not scored, or when the scored weight (coverage) is below 0.6. With zero coverage the score is `null`.

**Replaces.** v1's fixed similarity of 0.30 for missing text, which silently produced scores such as 0.86 from partial data.

**Alternatives rejected.** Counting missing dimensions as 0 (punishes missing data as if it were a mismatch); keeping a placeholder (hides the gap).

**Review step.** The bounded rescore never adjusts a dimension without evidence and uses the same coverage-weighted mean. A review that errors, or whose reviewer output has no parseable findings JSON, is `review_status = failed`; the pipeline stops the run as failed instead of reporting "no adjustments".

**Open.** The 0.6 coverage threshold is a default, not tuned; revisit with the labelled evaluation set.
