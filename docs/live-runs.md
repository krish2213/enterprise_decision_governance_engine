# Live runs

Measured facts from real runs on the deployed backend (Render free, Neon free, Singapore), oldest first. Each figure is a single measurement, not an average. There is no labelled evaluation, so nothing here is an accuracy figure. Inputs are synthetic (`inputs/`), labelled so in their first line.

How to repeat one: `python scripts/remote_run.py --url <backend URL> run`, then `show RUN_ID`.

## Deploy spike (2026-12-22, run `8293f485`)
Render free web service (Singapore, 0.1 CPU, 512 MB) and Neon free Postgres (Singapore). One full run with synthetic inputs (FlameX Foods document, Burger King document), run `8293f485`, through `scripts/remote_run.py`. These are single measurements, not averages.

| Measure | Result |
|---|---|
| First build | 2 min 8 s |
| Cold start (`wake` after more than 15 min idle) | 18 s |
| Run wall time (start request to `awaiting_approval`) | 131 s |
| Gemini calls | 15 (Flash-Lite) + 2 embedding calls |
| Serper credits | 9 |
| Claims | 12 verified of 13 |
| Memory peak (container cgroup) | 469 MB of 512 (API process peak 327 MB, tool-server peak 307 MB; shared pages counted once in the container figure) |
| Result | `insufficient_evidence`: demand fit had no verified client claim, although the uploaded document states the client's priorities; the review was skipped as designed. Diagnosed in Phase E2 step 1: the client claim was written but its quote reworded the source ("Burger King's" for "The company's"), so verification rightly dropped it. |

- **Bugs found and fixed:**
  - The MCP tool server starts with a cleaned environment, so on Render it had no Serper or Gemini key. The first run (`7177ec4f`) collected no evidence.
  - Evidence-collection errors were marked "recovered" when a run finished, which hid that first failure.
- **Not checked yet:** the client-IP check behind proxies, deferred to Phase G.

## Run after E2 steps 0–3 (2026-12-24, run `1d783f89`)
Same documents and principal, on CrewAI 1.15.54 and `mcp` 1.30.0, with numbered-sentence claims and full reads. One measurement each.

| Measure | Result |
|---|---|
| Run wall time | 161 s (the review ran this time) |
| Gemini calls | 18 (Flash-Lite, including Advocate and Skeptic) + 1 embedding call (full reads: no query embeddings) |
| Serper credits | 0 (all cached from the earlier runs) |
| Claims | 11 verified of 12; the client's priority need verified (it was dropped in `8293f485`) |
| Result | scored 0.886, reviewed 0.949; `target_size_fit` insufficient because of the size rule (B15), not missing evidence |
| Memory | container peak 512.0 MB including file cache; API process peak 375 MB (327 in E1) |

- **The memory figures in this run are incomplete.** The container peak includes the kernel's file cache, and the "children peak" (362 MB) turned out to include the API's memory at fork time, so the tool server's real size is unknown. Fixed afterwards: program memory is sampled during the run, and the tool server records its own peak. Re-measure on the next run.
- **Seen in this run:** CrewAI 1.15.54 raised the API process peak by about 48 MB on Render. `crewai_tools` alone adds about 42 MB on import (Windows), and EDGE uses only its MCP adapter. Proposal to the owner: use `mcpadapt` directly and remove `crewai-tools`.
- **Rule 4's live smoke run for the upgrade:** passed (the run completed, and the review ran).

## Run after the `mcpadapt` swap (2026-12-24, run `819f9348`)
Same inputs, after decision 0013 (`crewai-tools` removed) and the memory instrumentation. Each figure is a single measurement.

| Memory on Render (Linux) | Before (`1d783f89`, with `crewai-tools`) | After (`819f9348`) |
|---|---|---|
| API process peak | 375 MB | 300.5 MB |
| Tool server peak (its own figure) | not measured | 97.4 MB |
| Program memory peak (container, without file cache) | not measured | 334.7 MB of 512 |
| Container peak including file cache | 512.0 MB | 376.5 MB |

- **Evidence:** 12 of 12 claims verified, and all six dimensions scored. In `1d783f89`, size had been insufficient.
- **Calls:** 13 Gemini calls and 1 embedding call before the failure.
- **Failed:** "The review tool was never called". The Auditor answered without calling the review tool (1 call where earlier runs made 2). The review tool is a plain CrewAI tool in the API process and does not go through the MCP adapter. This is consistent with Flash-Lite's minimal thinking ending tool use early (BLOCKERS B12), but one run cannot prove the cause. Fixed: when the Auditor skips the tool, the pipeline runs the same review itself and records `run_by: pipeline` with a warning step. Phase E2 step 6 makes the review a code step outright.

## Runs after decision 0012 (2026-12-25)
Same synthetic inputs. Each figure is a single measurement.

| Run | What it tested | Outcome | Gemini calls | Wall time | Program memory peak | Items verified |
|---|---|---|---|---|---|---|
| `6c121557` | E2 steps 0–7 | Do Not Pursue (rule 3); not accepted: the client upload was not read (fixed: documents read by code) | 11 | 89 s | 325.3 MB | 12/12 |
| `95c6e06e` | E2 acceptance | Monitor (rule 5) | 11 | 94 s | 375.2 MB | 15/15 |
| `e6775060` | E3 cross-check, `GROQ_MODEL` missing | Monitor (rule 5), "Not cross-checked" | 11 | 93 s | 333.0 MB | 18/18 |
| `9ec1f60a` | E3 cross-check live | Pursue (rule 6, rubric 2); "Partly cross-checked", 11 of 19 claims judged, 2 rejected; 4 Groq requests, 8,404 tokens. Fixed after: failures reported in full, one retry, and Pursue now needs confirmed claims (rubric 3) | 11 | 224 s | 341.6 MB | 21/21 |

Serper credits were 0 in all four (cached). The tool server peaked at 95.7–96.4 MB.

## Other runs and what each changed

The full narrative of each finding is in git history (PLAN.md before 2026-12-26). In short:

| Run | Date | Result | What it changed |
|---|---|---|---|
| `0873f605` | 2026-12-24 | `awaiting_approval`; 4 needs, 3 Direct, 1 Partial; 15 Gemini calls, 147 s | Relative news dates turned into calendar dates; timing signals limited to projects, tenders, expansions and leadership changes; one need per object. |
| `407995e6` | 2026-12-24 | 5 needs, 4 Direct, 1 None; 107 s | A smaller stated figure is Partial at most; a single source of the cited kind is matched by code. |
| `235bd45d` | 2026-12-25 | Monitor; 14 of 19 claims judged; 9 Groq requests, 405 s | Claims numbered C1..Cn and replies held to a strict JSON schema. |
| `9c59d500` | 2026-12-26 | Qualify Further (rule 4); Cross-checked, 16 of 16 claims in 3 Groq requests; 11 Gemini calls, 223 s, 383.6 MB | Open items name their subject; restaurant and store counts no longer count as employees. |
| `51beccdd` | 2026-12-26 | 11 Gemini calls; the Researcher skipped itself | The Researcher may look for the company's own stated priorities; unreadable agent replies are never cached. |
| `565270c5` | 2026-12-26 | Figures not recorded in the docs | Today's date and source-type queries; result domains and snippets shown; collected links readable. |
| `9e8f54a9` | 2026-12-26 | The Researcher read 2 pages and confirmed a finding | Researcher page reads seen live. |
| `f36ea40d` | — | The Researcher read 2 pages and confirmed a finding; the outcome moved from Insufficient Evidence to Qualify Further (cached answers) | First live run where research changed the outcome. |
| `a6654743`, `f10b479e` | 2026-12-26 | Figures not recorded in the docs | Requirements matched per named standard; cross-check sends shared evidence once, counts real tokens, stops after 2 minutes; outreach placeholders rejected. |

Not recorded yet: the Gemini calls, Serper and scrape credits and memory of the Researcher runs above (9e8f54a9, f36ea40d), the cold start through Vercel, and the first real Zoho push.

## Synthetic prospects (E3, 2026-12-26)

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

### Findings and fixes

- **The Skeptic challenged timing signals with reasons that agreed with them** (Quillmere, Ostrell). For example: "...is an open project or tender, making it a valid current project". The challenge cited real sentences, so the arbiter accepted it. The cross-check then judged the reason itself, which the text supports, so the item stayed disputed. In Quillmere this means a Direct label on any need would give Monitor instead of Pursue.
  - Fix: a challenge is now sent to Groq as "the quoted text shows this finding is wrong: <finding>", and the review prompt says to challenge only what a sentence contradicts. Tested with fakes; not yet run live.
- **Halal and other supplier requirements were recorded as client needs** (Korvessa N3, Talvanto N3, Quillmere N3). The principal's compliance is in its document but is not listed as a service. These needs were labelled Unknown, Direct or Partial, and two of them were disputed. This did not change any outcome. Decided by the owner on 2026-12-26 and built as rubric 4: supplier requirements are listed apart from needs and checked against the seller's credentials (decision 0012). Not yet run live.
- **Brasavik Kitchens did not match** (run fbfbcb31): the Synthesizer listed descriptions as needs ("Operate 40 casual dining restaurants", "Employ 1,100 people", "Publish a printed menu twice a year", "Open restaurants daily", all passing mentions), and the Scorer matched the first Partial to the principal's 4,000 locations, so rule 2 could not fire and rule 4 did. Outreach and first-call questions were then drafted for a prospect with no need. Fix: the need rules now say a need is something the client wants to gain, fix, change or obtain, that a description of what the client is or does is not a need, and that a source without one gives an empty list. Tested only as prompt text; to be rerun live once.
- **The new challenge wording worked** (Pellwyn, run ee120796, after the fix was deployed): a Skeptic challenge whose reason did not concern its item was rejected by the cross-check ("The text does not mention adding plant-based burger patties").
- **Brasavik rerun after the fix** (run 97fee33a): no needs listed; the Synthesizer was asked once more (the retry when client sources exist but no need verifies) and again listed none, so rule 2 fired. The Skeptic disputed the distress check from the web financial-health result, which spoke of closures and restructuring although the company is invented (a search result about other companies). The cross-check rejected that challenge, so it changed nothing; it shows web results for unknown names can carry unrelated text.
- **Hybrid search not needed:** across the seven runs no stated need, fact or timing signal in a client document was missed, so the conditional hybrid-search item is not built.

### Supplier requirements, first live check (rubric 4)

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
