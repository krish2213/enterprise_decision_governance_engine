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
| 5 | Pellwyn Burger Kitchen | Do Not Pursue (rule 1) | — | not run yet (daily run cap) | — | | | | | |
| 6 | Brasavik Kitchens | Insufficient Evidence (rule 2) | — | not run yet | — | | | | | |

All four runs (2026-12-26):
- **Cross-check:** every run was "Cross-checked", with no reply unreadable. Groq rejected 6 of the matches it judged: two because the principal's figure fell short of the client's (Quillmere N1 and N2), and four where the matched service did not state that it meets the need (for example Halal certification matched to the principal's company description).
- **Evidence:** every cited item verified, 51 of 51.
- **Sources:** each run used 9 Serper credits and collected 7 web sources. No news was found for the invented names, and every fact and timing signal cited the client document.
- **Memory:** container memory including file cache reached 512 MB, the kernel freeing cache under pressure; program memory peaked at 382.3 MB.

## Findings and fixes

- **The Skeptic challenged timing signals with reasons that agreed with them** (Quillmere, Ostrell). For example: "...is an open project or tender, making it a valid current project". The challenge cited real sentences, so the arbiter accepted it. The cross-check then judged the reason itself, which the text supports, so the item stayed disputed. In Quillmere this means a Direct label on any need would give Monitor instead of Pursue.
  - Fix: a challenge is now sent to Groq as "the quoted text shows this finding is wrong: <finding>", and the review prompt says to challenge only what a sentence contradicts. Tested with fakes; not yet run live.
- **Halal and other supplier requirements were recorded as client needs** (Korvessa N3, Talvanto N3, Quillmere N3). The principal's compliance is in its document but is not listed as a service. These needs were labelled Unknown, Direct or Partial, and two of them were disputed. This did not change any outcome. Not changed yet: the open question is whether a supplier requirement should be a need at all, or a deal-breaker check.
