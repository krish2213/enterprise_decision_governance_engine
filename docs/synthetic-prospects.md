# Synthetic prospects (E3)

Six fictional companies (`inputs/synthetic/`), each written to trigger one outcome rule
(decision 0012) against the FlameX Foods principal. The owner approved the intended
outcomes on 2026-12-26. Each prospect is run once on the live backend
(`scripts/remote_run.py`).

These are fixtures, not an evaluation. Each run is reported as matched or not matched,
with measured facts only. There are no accuracy claims.

| # | Prospect (synthetic) | Intended | Run | Result | Matched | Gemini calls | Groq requests (tokens) | Serper credits | Time | Program memory peak |
|---|---|---|---|---|---|---:|---:|---:|---:|---:|
| 1 | Korvessa Burgers | Pursue (rule 6) | ec1b3f86 | Pursue (rule 6) | yes | 11 | 2 (4,097) | 9 | 187 s | 377.6 MB |
| 2 | Talvanto Grill | Monitor (rule 5) | 62e7ba4f | Monitor (rule 5) | yes | 9 | 2 (4,002) | 9 | 164 s | 378.6 MB |
| 3 | Quillmere Foods | Qualify Further (rule 4) | 6747ebb4 | Qualify Further (rule 4) | yes | 11 | 2 (4,642) | 9 | 126 s | 381.0 MB |
| 4 | Ostrell Payments | Do Not Pursue (rule 3) | 6507cde5 | Do Not Pursue (rule 3) | yes | 10 | 1 (1,758) | 9 | 61 s | 382.3 MB |
| 5 | Pellwyn Burger Kitchen | Do Not Pursue (rule 1) | ee120796 | Do Not Pursue (rule 1: size 28 < 100) | yes | 10 | 2 (4,653) | 9 | 186 s | 377.4 MB |
| 6 | Brasavik Kitchens | Insufficient Evidence (rule 2) | fbfbcb31 | Qualify Further (rule 4) | **no** | 11 | 1 (2,022) | 9 | 77 s | 378.9 MB |
| 6 (after fix) | Brasavik Kitchens | Insufficient Evidence (rule 2) | 97fee33a | Insufficient Evidence (rule 2: 0 needs, 9 services) | yes | 11 | 1 (966) | 0 (cached) | 99 s | 333.1 MB |

Result: 5 of 6 matched on the first run; the sixth matched after one prompt fix (below). Each prospect ran once, so these show that each rule can fire on live model output, not how stable an outcome is across reruns.

Runs 1 to 4 (2026-12-26):
- **Cross-check:** every run was "Cross-checked", with no reply unreadable. Groq rejected 6 of the matches it judged: two because the principal's figure fell short of the client's (Quillmere N1 and N2), and four where the matched service did not state that it meets the need (for example Halal certification matched to the principal's company description).
- **Evidence:** every cited item verified, 51 of 51.
- **Sources:** each run used 9 Serper credits and collected 7 web sources. No news was found for the invented names, and every fact and timing signal cited the client document.
- **Memory:** container memory including file cache reached 512 MB, the kernel freeing cache under pressure; program memory peaked at 382.3 MB.

## Findings and fixes

- **The Skeptic challenged timing signals with reasons that agreed with them** (Quillmere, Ostrell). For example: "...is an open project or tender, making it a valid current project". The challenge cited real sentences, so the arbiter accepted it. The cross-check then judged the reason itself, which the text supports, so the item stayed disputed. In Quillmere this means a Direct label on any need would give Monitor instead of Pursue.
  - Fix: a challenge is now sent to Groq as "the quoted text shows this finding is wrong: <finding>", and the review prompt says to challenge only what a sentence contradicts. Tested with fakes; not yet run live.
- **Halal and other supplier requirements were recorded as client needs** (Korvessa N3, Talvanto N3, Quillmere N3). The principal's compliance is in its document but is not listed as a service. These needs were labelled Unknown, Direct or Partial, and two of them were disputed. This did not change any outcome. Decided by the owner on 2026-12-26 and built as rubric 4: supplier requirements are listed apart from needs and checked against the seller's credentials (decision 0012). Not yet run live.
- **Brasavik Kitchens did not match** (run fbfbcb31): the Synthesizer listed descriptions as needs ("Operate 40 casual dining restaurants", "Employ 1,100 people", "Publish a printed menu twice a year", "Open restaurants daily", all passing mentions), and the Scorer matched the first Partial to the principal's 4,000 locations, so rule 2 could not fire and rule 4 did. Outreach and first-call questions were then drafted for a prospect with no need. Fix: the need rules now say a need is something the client wants to gain, fix, change or obtain, that a description of what the client is or does is not a need, and that a source without one gives an empty list. Tested only as prompt text; to be rerun live once.
- **The new challenge wording worked** (Pellwyn, run ee120796, after the fix was deployed): a Skeptic challenge whose reason did not concern its item was rejected by the cross-check ("The text does not mention adding plant-based burger patties").
- **Brasavik rerun after the fix** (run 97fee33a): no needs listed; the Synthesizer was asked once more (the retry when client sources exist but no need verifies) and again listed none, so rule 2 fired. The Skeptic disputed the distress check from the web financial-health result, which spoke of closures and restructuring although the company is invented (a search result about other companies). The cross-check rejected that challenge, so it changed nothing; it shows web results for unknown names can carry unrelated text.
- **Hybrid search not needed:** across the seven runs no stated need, fact or timing signal in a client document was missed, so the conditional hybrid-search item is not built.

## Supplier requirements, first live check (rubric 4)

Run 539b8de5 (Korvessa Burgers, 2026-12-26). 13 Gemini calls, 2 Groq requests (4,222 tokens), 0 Serper credits (cached), 159 s, 23 of 23 items verified, program memory peak 379.3 MB.
- **Requirements worked as intended.**
  - The Company Analyst listed six credentials, all held and self-declared: US FDA, EU EFSA, Halal, Kosher, ISO 22000 and BRCGS.
  - The Synthesizer listed the two requirements apart from the needs. Both mandatory, whole-deal requirements (Halal, ISO 22000) came out Met, self-declared, and no longer appear among the needs.
- **Outcome: Qualify Further, not Pursue.** The cross-check rejected all three Direct matches:
  - N3, rightly: the client wants beef, chicken and plant-based patties, and the principal lists veg, chicken and plant-based, so there is no beef.
  - N2, arguably: it was matched to the plant-based formulations rather than the ready-to-deploy patties.
  - N1: "98% taste consistency" was rejected for "consistent taste" because the text "does not state it fully meets the need". Groq has rejected this same match in five runs.
- **Fix:** the cross-check claim said "fully meets", which Groq read as needing the text to state full fulfilment. The claim now uses the Scorer's own definitions: Direct means "addresses the need as stated, covering everything it names, including any stated figure"; Partial means "addresses part, but not all". Both steps now judge the same thing. The Scorer's labels are unchanged, and the N3 rejection (no beef) would still stand. Not yet run live.
- **Approver note:** the Auditor took 3 Gemini calls for its note (1 in every earlier run), probably because its first replies did not parse; the cause is not confirmed. The note was stored, and the run stayed within budget. Not investigated further yet.
