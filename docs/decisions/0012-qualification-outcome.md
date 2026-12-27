# 0012 — Replace the weighted score with an evidence-backed qualification outcome (2026-12-23)

**Context.** The deploy spike (run `8293f485`) ended `insufficient_evidence` although the uploaded client document states the client's priorities. Reviewing the scoring end to end (scoring brief, 2026-12-22) showed the weighted score cannot be defended without labelled data: the weights (0.4/0.2/0.1…), the 0.6 threshold and the cosine "demand fit" are all unlabelled guesses, and demand fit compared agent-written text, not source text. The owner had the brief reviewed by other AI assistants and brought back a redesign (2026-12-23), adopted here with the owner's answers.

## Decision
EDGE stops producing a 0–1 score. Each run ends in one of five **outcomes**, decided by code from verified evidence:

| Order | Condition | Outcome |
|---|---|---|
| 1 | A deal-breaker is proven and not contradicted | Do Not Pursue |
| 2 | No proven client need, or no proven principal service | Insufficient Evidence |
| 3 | Every need is labelled None | Do Not Pursue |
| 4 | No Direct match on a stated priority, or a deal-breaker check is unknown or disputed | Qualify Further |
| 5 | No dated timing signal within the timing window | Monitor |
| 6 | Everything else | Pursue |

Code applies the rules in order and stops at the first match. Other missing facts are listed as gaps and do not change the outcome.

**Evidence.**
- Each source is split into numbered sentences when it is stored. Agents cite `source_id` and sentence numbers; code copies the text, so a stored quote always matches its source. The existing normalised substring check stays for claims in the old shape.
- Uploaded documents up to a size limit are read in full; larger ones use retrieval.
- Simple keyword rules flag sentences about priorities, needs, size, compliance and timing, and those sentences are always given to the agents.
- If non-empty sources yield no client need, the collector retries once (this replaces the planned "gap loop").

**Need matrix.**
- Each client need carries its quote and whether it is a **stated priority** or a **passing mention**.
- Each need is matched to the best principal service (with its quote) in one batched call. The label is **Direct, Partial, None or Unknown**, with a one-line reason:
  - **Unknown:** we could not tell.
  - **None:** the principal's material was checked and nothing fits.
- Counts are shown (for example "2 direct, 1 partial, 1 unmatched"). There is no percentage and no similarity score.
- Embeddings stay for retrieval only.

**Deal-breakers** (only these unless the owner adds more):
- **Below the minimum client size.** Default: a quoted employee count below **100**. The preferred range is 500–50,000, shown as information only. There is no maximum.
- **A mandatory regulation the principal cannot meet.** The default list is **empty**, and an empty list means "not applicable", not "unknown".
- **Financial distress**, proven only by a dated bankruptcy or insolvency filing, a debt default, or a going-concern warning.

A single news item about layoffs or a lawsuit is a risk to show, not a deal-breaker.

A check is **unknown** only when its sources failed or were never collected. Searching and finding no sign of distress counts as checked. Values the principal's documents state (with a quote) override the defaults, and the record says which source applied.

**Timing.** A dated signal (a project, tender, expansion or leadership change) within the last **6 months** (owner, 2026-12-23), configurable.

*Implementation notes (E2 step 4, 2026-12-24):*
- Upcoming dated events (a tender opening next quarter) also count.
- A month-only date counts if any day of that month falls inside the window.
- The date is the agent's reading of the cited text, because news dates are often relative ("3 days ago"); the record labels it so, and the cross-check judges it.
- Settings: `EDGE_TIMING_WINDOW_MONTHS`, `EDGE_MIN_CLIENT_EMPLOYEES`, `EDGE_UNSUPPORTED_REGULATIONS`.
- Every cited item must come from the right side: needs, facts and timing from client sources; services and limits from the principal's documents.

*Implementation notes (E2 step 5, 2026-12-24), `edge/outcome.py`:*
- **Size:** a headcount counts only when its figure also appears in the quoted text. With several figures, the largest decides, so a deal-breaker is proven only when every quoted figure is below the minimum. No figure, with sources collected, is "not found": checked, listed as a gap, not unknown.
- **Unknown:** a check is unknown only when none of the source kinds that can answer it was collected and a fetch failed:
  - size: uploaded documents or web size/overview; fails when the web search failed;
  - regulation: uploaded documents or web procurement context;
  - distress: news or web financial-health results.
- **Regulation:** a client regulation matches an unsupported one when either name contains the other, ignoring case.
- **Distress:** a distress fact proves the deal-breaker only with a date; without one it is a gap.
- **Order of retirement:** the weighted score keeps running beside the outcome until the review (step 6) and the reporter and CRM (step 7) read the outcome instead.

*Implementation notes (E2 steps 6 and 7, 2026-12-25), `edge/review.py`, `main.py`, `edge/crm.py`:*
- **What each role may challenge:** the Advocate argues for the lead: needs labelled None, Partial or Unknown, and proven deal-breakers. The Skeptic argues against it: needs labelled Direct or Partial (including a stated figure the service does not reach), timing signals in the window, and deal-breakers found clear or not found. At most 3 challenges per role, one per item.
- **Arbiter:** a challenge is accepted when it names a challengeable item and cites existing sentences of a run source (at most 3; code copies the quote). The arbiter does not judge whether the quote supports the challenge; that is the E3 cross-check's job, and the approver sees every accepted quote.
- **Disputed needs:** a disputed need still counts as a verified need for rule 2, cannot count towards Pursue (rule 4), and cannot make every need None (rule 3), so a challenge alone never turns a lead into Do Not Pursue.
- **Failure:** an LLM error or an unparseable reply fails the review and the run; the outcome is then shown as not reviewed, never as "no change".
- **CRM:** Lead Status follows the outcome (Pursue: Pre-Qualified; Qualify Further and Insufficient Evidence: Not Contacted; Monitor: Contact in Future; Do Not Pursue: Not Qualified). `EDGE_Check_Status` carries the cross-check status (E3); before E3 every run read "Not cross-checked".

*Implementation notes (E3 cross-check, 2026-12-25), `edge/crosscheck.py`, `edge/groq.py`:*
- **What is checked:** every claim that can move the outcome: each need, each Direct or Partial match, the headcount behind the size check, proven regulation and distress findings, timing signals in the window, and each accepted review challenge.
- **Challenges are checked too:** live run 95c6e06e showed weak challenges disputing items, because the arbiter only proves the quote exists. A challenge the cross-check rejects no longer disputes its item. This is the cross-check judging support, as above, applied to the review's own claims.
- **Partial results:** if some batches fail, the judged claims stand and the run reads "Partly cross-checked", naming how many were judged.
- **Pursue needs confirmation (rubric 3, owner 2026-12-25):** live run 9ec1f60a reached Pursue on three timing signals (holiday traffic, a promotion, a product launch) that the prompt excludes and the cross-check never judged, because their batch failed. Once the cross-check has run, Pursue needs at least one Direct stated-priority match and one timing signal in the window whose claims the cross-check judged supported. Without a confirmed match the run is Qualify Further (rule 4); with a match but no confirmed timing it is Monitor (rule 5); a gap names each unconfirmed item. If Groq is unavailable, no run is Pursue. No other outcome changes. This narrows the earlier "the outcome stands" for Pursue only. Runs before this record rubric 2.
- **Supplier requirements (rubric 4, owner 2026-12-26):** the synthetic runs showed conditions such as "suppliers must hold Halal certification" recorded as client needs and matched to services almost at random. A supplier requirement is any condition a supplier must meet to be considered: a certification, licence, law, security or privacy standard, data location, insurance or similar. It is not a service, and nothing in the code names a certification or an industry: EDGE must work for any industry and country.
  - **Listing and checking:** the Synthesizer lists requirements (statement, exact standard name as written, mandatory or preferred, whole deal or part), and mixed sentences are split into need, requirement and timing signal. The Company Analyst lists the seller's credentials, each held, not held or planned and cited. The Scorer checks each requirement against those credentials, in the same call as the need labels, as Met, Not met or Unknown. Code then verifies the result:
    - Met needs a held credential.
    - Not met needs a not-held or planned statement.
    - Silence is Unknown.
    - One standard is never equal to another: the requirement's exact name must appear in the seller's quote.
    - A standard name not in the client's own text drops the requirement.
    - A need that names a requirement's standard is dropped, so a met requirement never counts as a Direct match.
    - Every seller statement is labelled self-declared. There is no certificate upload yet, so nothing is labelled as certified.
  - **Effect on the outcome:**
    - Rule 1: a mandatory requirement that applies to the whole deal, is proven not met and has no stated plan to meet it gives Do Not Pursue.
    - Rule 4: any other unresolved mandatory requirement (unknown, disputed, not met with a stated plan, or not met for part of the deal only) gives Qualify Further.
    - Preferred requirements are shown as gaps and never gate.
  - **Review, cross-check and explanation:**
    - The Advocate may challenge a requirement found not met; the Skeptic may challenge one found met.
    - The cross-check judges the client's quote and the seller's statement.
    - "What could change the outcome" tries each unresolved mandatory requirement as met and as not met.
  - **Limit:** a stated plan counts as a way to meet the requirement in time; its date is not compared with any deadline the client gives.
- **Generic conduct clauses (rubric 5, owner 2026-12-27):** only a mandatory requirement that names something specific and checkable can block. A generic conduct clause (lawful, ethical, code of conduct) is shown as "Confirm in the contract" and does not block, unless the seller is known not to meet it. Unclear and mixed clauses still block. Code decides from the verified quote; see decision 0016.
- **Retry:** claims left without a verdict are sent once more in batches half the size; every batch failure is recorded with its claims and cause.
- **Limits:** from configuration (owner's Groq console, 2026-12-25). Each request stays under 5,000 tokens including the reply and the reasoning; requests are spaced to 10 a minute and 8,000 tokens a minute.

**Review.**
- Advocate and Skeptic challenge need labels and deal-breaker findings; they no longer move scores. The deterministic arbiter marks an item **disputed** when a challenge cites a verified opposing quote. A disputed item cannot count towards Pursue or prove a deal-breaker.
- The bounded rescoring (max 0.10 per dimension) is retired with the score.

**Second checker (Groq).**
- In one or two batched calls, Groq checks whether each quote, with its surrounding sentences, supports its claim and match label. Groq is not shown Gemini's confidence or the outcome.
- A rejected item becomes disputed.
- If Groq is unavailable, the outcome stands and is shown as **Not cross-checked**, never as passed.
- Results are cached by quote, claim and model. Groq is used for this role only.

**Agent roles** (all 7 kept, hard rule 2):

| Agent | Job |
|---|---|
| Principal Company Analyst | services, ideal customer, deal-breaker settings |
| Client Data Collector | research and numbered sources |
| Client Context Synthesizer | client needs, facts and timing signals |
| Lead Scoring Model | match needs to services and explain gaps; code decides the outcome |
| Senior Compatibility Auditor | challenge matches, find contradictions, write the approver note |
| Final Report Presenter | short executive report |
| Outreach Strategist | outreach and first-call questions |

**Approver.**
- The Approval screen shows the outcome, the rule that produced it, open gaps and the cross-check status.
- "What could change the outcome": code re-runs the rules with each unknown resolved.
- The approver may **override** the outcome with a required reason. The override is stored beside the original, and both go to the audit log.

**Zoho fields** (owner: reuse the existing set):
- `EDGE_Verdict` takes the final outcome.
- New `EDGE_Check_Status` takes Cross-checked, Not cross-checked or Disputed.
- `EDGE_Run_ID` is unchanged.
- `EDGE_Score` is left empty for new runs.
- The rule that fired, the need counts, and any override with its reason go in the Description.

**Old runs** stay viewable: each run records a `rubric_version`. Runs made before this change show their weighted score, labelled "scored with rubric v1".

## Alternatives rejected
- **Keep the score and tune the weights:** there are no labels to tune against (hard rule 7).
- **Hybrid search (RRF/BM25) first:** it improves retrieval, not judgement. Kept as a last, conditional step, only if documents are still being missed after full reads and keyword flags.
- **Gemini judging its own claims:** replaced by Groq, a different model family.
- **Optional Advocate/Skeptic rebuttal round:** superseded by label challenges.
- **A "do not upload confidential files" notice:** conflicts with decision 0011. The form instead states the fact: "documents are sent to Gemini's free tier, which may use them to improve Google's products."

## Open (recorded in `docs/BLOCKERS.md` B16)
- Groq's free-tier limits: reported as 10 requests a minute, 100 a day, 8,000 tokens a minute and 200,000 tokens a day. Confirm in the Groq console, and confirm its terms for a public site.
- Whether Gemini's free-tier terms allow serving users in the EU, UK or Switzerland. Unverified; the owner checks.
- Whether the `EDGE_Check_Status` field can be created on Zoho's Free edition.
- The six synthetic test prospects and the outcome each is designed to trigger are owner-approved test fixtures. Results are reported as "fixture matched or not", never as accuracy.
