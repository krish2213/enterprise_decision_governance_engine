# 0014: An 8th agent, the Researcher: a bounded research loop (2026-12-26)

**Context.** Until now every agent runs once, in a fixed order, and code decides the outcome. That is strong on governance but has no autonomy: no agent plans or chooses its next step. After the first decision and the cross-check, `could_change` already names the open items that would change the outcome. A bounded agent can work on those items: plan, act with tools, look at the result, and plan again. Code keeps the decision.

**Decision** (owner-approved 2026-12-26):

- **The 8th agent.** The **Researcher** is a LangGraph subgraph. It runs after the cross-check and before the approver note.
  - It is not a CrewAI agent. Each step is one LLM call that returns one typed action, so each step can be validated, recorded and faked in tests.
  - CrewAI's `max_iter` cap is not exact, which is a second reason not to use it.
  - Hard rule 2 now reads "Keep all 8 agents".
- **Same Gemini key and project as the other agents.** A second project's key was proposed and dropped. Google's terms forbid getting around usage limits, including by spreading one application over several projects. The Researcher's calls count against the same daily budget.
- **Open items (code decides which are eligible).** They come from `could_change`, whatever the first outcome is, Pursue included.
  - **The web:** the timing signal (a dated signal in the window, including an unconfirmed one), and the unknown deal-breaker checks for size, distress and regulation.
  - **The seller's documents only, never a web search:** an unresolved mandatory supplier requirement (does the seller hold, not hold or plan it?), and an undisputed need labelled Unknown or Partial (does a seller service cover it?).
  - **Items the outcome rests on (added by the owner, 2026-12-26):** the timing signals a Pursue counts, and a proven distress or regulation finding behind rule 1. These are eligible only when quoted from a public source; a client's own document is never searched for or contradicted on the web.
  - **Not eligible:** disputed items and unconfirmed need matches. Those are judgements, not missing facts.
- **What the agent decides:** which open items to work on and in what order, its queries, which search results to open, and when to stop.
- **What code decides:** which items are eligible, the budgets, every quote check, the company check, merging into the matrix, and the outcome.
- **Caps per run:**

| Cap | Limit |
|---|---|
| Items | 2 |
| Searches | 4 |
| Page reads | 2 |
| Gemini calls | 10 (one plan, up to seven turns, two checks) |
| Time | 3 minutes |

  - The loop stops after two steps in a row that find nothing new. Unfinished items are "not found".
- **Against confirmation bias:**
  - The agent gets a neutral question for each item (for example "Has X announced a dated project … since June?"), never the outcome or which way an item would change it.
  - For a web item, a finding counts only after a supporting search and an opposing search have both run for it.
  - Every finding is checked by a separate LLM call that sees only the question and the numbered sentences, then by the Groq cross-check, which sees only the claim and its quote.
  - Results are confirmed, refuted or not found. "Not found" changes nothing.
  - **What a refutation does (owner, 2026-12-26):** a refuted item the outcome rests on becomes disputed, like an accepted review challenge with a verified opposing quote. The Groq cross-check judges it the same way: if Groq rejects the refutation, the item stays counted. Then the rules run again. A refuted item the outcome does not rest on is only recorded. A seller document saying the seller does not hold, or is still working towards, a required standard is a finding (not met), as before.
- **Evidence:**
  - Only text read from a fetched page can change the outcome; a search snippet is only a lead.
  - Only URLs that a search returned in this run may be opened.
  - Page text is stored as a numbered source and wrapped as untrusted data.
  - A timing signal needs a date: the event date if the cited text states it, otherwise the page's publish date (structured data, then the page's metadata, then the search result's date). A modified date is never used. An undated page cannot confirm timing.
- **Company check:** a page counts only if a cited sentence names the company and one of these also holds:
  - the page's domain contains the company's name;
  - the sentence states a location or sector that the run's public overview sources also state.
- **Guards (each a rejected action that still uses up a turn):**
  - a duplicate query (normalised);
  - a query that copies six or more words in a row from a client document, or leaves out the company's name;
  - a URL not returned by a search;
  - an action on an item that is not eligible, or on the wrong channel;
  - "finish" while an eligible item is untried and budget remains.
- **No CRM tool.** The Researcher's only tools are: search (Serper web or news), read a page (Serper's scrape endpoint), and read the seller's documents.
- **Client documents stay out of the Researcher's prompt.**
  - Item questions use the agents' own one-line statements and the standard's name, never quotes from client documents.
  - Need and requirement items never reach a web search. Only seller-document items carry a statement.
  - Web questions are built from the company name and the item type alone.
- **After the loop:**
  - Verified findings are added to the matrix, marked `found_by: researcher`.
  - The cross-check runs again; claims already judged come from its cache.
  - The six rules run again.
  - The Advocate/Skeptic review is not run again.
  - A `research` artifact stores the plan, every step (including rejected actions and the reason), each item's result, the stop reason, the outcome before and after, and the calls and credits used.
- **Skipped (recorded, never silent):**
  - When `EDGE_RESEARCH=off`.
  - When the Serper free credits left (2,500 minus what this database has recorded) fall below 300.
  - When the daily Gemini budget cannot fit the loop plus the rest of the run.
  - When there is no eligible item.
- **Failure handling:** if the loop fails, the original decision stands, the run continues to approval, and the artifact reads `failed` with the reason.

**Changes after an independent review (2026-12-26, owner-approved):**
- **The second cross-check** is built from the outcome as it stands after research, so every finding the Researcher added has its claim. A Researcher finding counts only once the cross-check confirms it. One that is rejected or gets no verdict is disputed, so a new deal-breaker without a verdict gives Qualify Further, never Do Not Pursue.
- **First-pass rejections are kept** while the claim's quotes are the same, even if its wording changed or Groq cannot run. Only new evidence with a different quote is judged again.
- **Dates:**
  - Normal formats are recognised: "5 March 2021", "March 2021", "Nov 2, 2026", 2026-11-02.
  - An event date counts only if the quote states that same date; otherwise the item is undated.
  - The publish date is used only when no event date is given and the quote names no date before the window.
- **Company check:** whole names only.
  - A label of the page's host, hyphens removed, must be the company's whole name run together, with or without legal-form words. So burgerking.com passes for "Burger King", and banking-news.com does not.
  - Names and anchors in sentences match as whole words.
- **Refused actions** use a turn but are not empty steps. After a refused "finish", the next turn names the untried items. An item never tried is `not_tried`.
- **Counted timing signals:** the question and the check prompt name the event. A refutation needs the checker to say the sentences are about the same event, and the quote must share the event's key words. News about another event is "not found".
- **Rate limits:**
  - One per-minute window is shared by every Gemini call in the process, whichever run or step makes it.
  - Retries wait 5, 10, 20 and 40 s, 75 s in all, which outlasts a per-minute 429.
- **Malformed replies are never cached:** the review's and the Researcher's replies must be a JSON object, and an agent's reply must fit its response model. A malformed reply already in the cache is ignored.

**Changes after live run 51beccdd (Jollibee, 2026-12-26, owner-approved):** the Researcher skipped itself: the only open item was N1, a disputed need, which is not eligible. Both client needs were wrong: N1 was a result Jollibee had already achieved, and N2 was withholding-tax wording from standard supplier terms.
- **A new web item, `priorities`.**
  - **When it is eligible:** no need has an undisputed Direct match on a stated priority, or no need is verified. It is not eligible when a deal-breaker is proven, because rule 1 decides the outcome whatever the needs are.
  - **Its question:** "What current business priorities, plans or problems has {company} publicly stated?"
  - **Neutral prompts:** no prompt names the seller, its services or the outcome. The rule about seller documents appears only when a seller-document item is also open.
  - **Its second search:** `outdated`, which looks for evidence that a priority is finished, cancelled or out of date, in place of `oppose`. A finding counts only after both searches.
- **What a priorities finding adds.**
  - **At most 2 needs,** only from fetched pages (`research_page` sources).
  - **Each need is checked by code:** it must have an exact quote, and that quote must not be a result already achieved or legal, tax or supplier wording. The page must also pass the company check.
  - **The Researcher never labels a need.** Code sends the new needs to the existing Scorer in one extra call, then to the Groq cross-check, then to the rules. Needs the Scorer labels None are kept.
- **A found need whose need claim the cross-check does not confirm** (rejected or not judged) is marked `unconfirmed`. It is still shown and listed as disputed, but the rules leave it out. So it cannot support Pursue, cannot cause Do Not Pursue, and cannot lift Insufficient Evidence. A confirmed one counts like any other need.
- **A found need confirmed with only its match rejected** (owner, 2026-12-26, run 9e8f54a9: "0 proven client needs" although Groq confirmed both needs) is kept in the rules and counts as proven; the need is disputed, so its match can neither support Pursue nor cause Do Not Pursue. `research.match_disputed` lists such needs.
- **The budget:** the skip check reserves one more Gemini call for the Scorer. The Researcher's cap stays at 10.
- **Synthesizer:** a need must be a current priority, plan or problem of the company. A result already achieved, legal or tax wording, and standard supplier or contract terms are left out. An announced expansion supports a need only if the cited sentence states the need. Code drops a cited need whose quote is plainly legal, tax or supplier wording, or a result already achieved with nothing still ahead (`not_a_need`), and records why.
- **Unreadable replies:**
  - An agent's reply that does not hold its output model is never cached, whether or not CrewAI passes a `response_model`.
  - Each structured task is asked once more, which is a fresh call because the bad reply was not cached.
  - A second unreadable reply stops the run with a clear message. It is never treated as empty data or as Insufficient Evidence.

**Changes after live run 565270c5 (2026-12-26, owner-approved; the caps are unchanged):** the Researcher ran safely but chose weak sources. It used two of its four searches, then read a business-school case study and a strategy blog, neither of which stated a current plan. A dated expansion news item already collected by the run was not readable.
- **Queries:**
  - The agent is told today's date.
  - It is asked for short, natural queries aimed at one source type (annual report, investor relations, press release, CEO interview, established news outlet), with the current or previous year.
- **A second look before reading:**
  - Each result is shown with its domain, title, date and snippet. A result on the company's own domain is marked.
  - If no result is the company's own site, a filing or regulator, or an established news outlet, the agent should use a remaining search with a different angle before reading a weaker page.
  - Each step's record now keeps the domain and the snippet.
- **Collected results are readable:**
  - The news and web tools store the public links they return as run artifacts (`collected_links_news`, `collected_links_web`; for web, the first three per topic, whose snippets became evidence).
  - The Researcher lists them, and `read_page` may open them. Client documents are never among them.
  - The same page, company and date checks apply.
- **What counts as a plan** (the Synthesizer and the check):
  - A sentence saying the company plans, aims or has launched a strategy to do something is a current plan. It is quoted as stated, with no need added that it does not mention.
  - A past opening or launch alone is not a plan, and the code check treats it as a result already achieved.

**Changes after live runs a6654743 and f10b479e (2026-12-26, owner-approved; the caps are unchanged):** In run a6654743 the Researcher read two pages and never searched, and both company checks failed: one page said "the Company", the other used the legal name "Jollibee Foods Corp.". In run f10b479e it skipped: four open supplier requirements blocked Pursue, but no single one changed the outcome. The cross-check took 7 minutes, and the outreach came back as "Test".
- **Eligibility:** the open items behind the rule that fired are eligible too, even when no single one would change the outcome. For rule 4 these are unknown mandatory requirements, unknown checks, and Partial or Unknown needs; for rule 5, or an unconfirmed timing signal, the timing item. The agent still works on at most 2 items.
- **Order:** the last page read is refused until its item has had a search, so a finding can still count.
- **Company check:**
  - A cited sentence may say "the Company" (or "we", "the group") when the page's title or text names the company.
  - A legal name on the page ("Acme Foods Corp.") ties it to the company when the run's public sources state that legal name, or its longer core name. An anchor that is the company's own name is treated as a name, not as a location.
  - A page whose legal name differs from the public sources' is rejected as a same-name company.
- **Timing:** a finding counts only as a project, tender, expansion, investment, leadership change, system change or supplier change. Code drops a plain promotion, menu item or traffic story, here and in the Synthesizer's signals (`not_timing`).
- **Cross-check (decision 0012):**
  - Each passage of evidence is sent once per batch, and Groq's reported token use replaces the reservation in the per-minute count.
  - Each pass has a 120-second limit (`CROSS_CHECK_SECONDS`). Claims not judged by then stay unchecked, and an unchecked claim is never confirmed, so Pursue still needs confirmation.
  - The cross-check runs as its own stage (agent `cross_check`).
  - A quote under a section heading is sent with that heading.
  - A Partial claim asks only whether the service covers part of the need.
  - A requirement or regulation from a public page names the company in its claim. If the cross-check rejects it, it is dropped (`not_about_company`) instead of disputed. One from the client's own document stays disputed and blocking.
- **Supplier requirements:**
  - Code matches each standard a requirement names to a seller credential that names it, in both the credential's statement and its quote. "Halal" meets "Halal certification", and in "FDA/USDA" each standard is checked on its own.
  - Names are compared as whole words in a row, so ISO 2200 is not ISO 22000 and FDA is not USDA. Different standards are never equal.
  - A requirement met for only part of the deal records its region or scope as unconfirmed, as a gap that does not gate.
- **Outreach:** code rejects a placeholder or empty draft, an invented named person, or open items with no first-call question. The strategist is asked once more with the problems named. A second bad draft is saved as "Outreach could not be generated", and the run continues.
- **Logs:** CrewAI's verbose output is off unless `EDGE_CREW_VERBOSE=on`.
- **Dropped needs** keep their statement and quote, so a drop can be judged.

**Unverified (checked on the first live run):**
- ~~Serper's scrape endpoint~~: settled with one real read on 2026-12-26 (BLOCKERS B18). The response has `text`, `markdown`, `metadata`, `jsonld` and `credits`; that page cost 2 credits, and its publish date was `jsonld.datePublished`. A page read can cost up to about 10 credits (owner, 2026-12-26), so the Researcher's worst case is 4 searches (4 credits) plus 2 page reads (about 20), about 24 credits. A whole run can use about 33 (9 for collection).
- Real Gemini calls, Serper credits and peak memory per run.
- The credit count sees only usage recorded in this database. Searches made with the same key from another database are not counted.

**Alternatives rejected:**
- **A second Gemini project:** see above.
- **CrewAI `Agent` with `max_iter`:** the loop is hidden inside one call and the cap is not exact.
- **`langchain-google-genai` with a prebuilt ReAct agent:** it would be a new dependency, and the version it needs conflicts with the `google-genai` version that CrewAI 1.15.54 pins.
- **Looping the Client Collector:** it does fixed intake. Open-ended investigation is a different role.
- **Running the subgraph as a node in the outer graph:** the analysis is one node, because the agents share one MCP session (decision 0008). The Researcher runs inside that node. Its steps are recorded in the artifact, not checkpointed one by one: a restart during the loop fails the run like any other analysis step.
