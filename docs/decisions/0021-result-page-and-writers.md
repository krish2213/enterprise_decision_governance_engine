# 0021: The Result page, its written lines, contact details and email drafts

Date: 2027-01-02. Owner's decision (part 5 of 9 of the new pages).

## Choice
- **Code decides, writers word.** `edge/result_view.py` builds every field of the Result from
  saved data: outcome, ticks, claim statuses, times, steps, which reasons and questions
  appear. Five small calls to a second Groq model (`edge/writers.py`) only word them.
- **One function, one registry.** Each part has a prompt, an input model and a strict output
  model. The headline runs first and is given to the others.
- **Checks in code:** the ids are exactly the given ones, an outcome field equals the saved
  one, every number is in the facts (an agent's note does not count), no code name. A
  sentence is never searched for an outcome.
- **A failed part** is asked for once more, then Gemini, then a plain line made by code, for
  that part only. A limit or a missing model goes straight to Gemini. All five share
  `EDGE_WRITER_SECONDS` (90). Gemini is not used when the day's calls are needed by the
  outreach step. Nothing here fails an analysis; a stop still ends it.
- **Inside the Auditor and Reporter step**, after the report, for every outcome. Questions
  are not written for Do Not Pursue.
- **The questions left the outreach call.** One reader (`result_view.first_call`) gives the
  new ones, or the old ones for older analyses.
- **Agents' notes:** every agent that returns an object adds `context_note`; a missing one
  never fails the analysis. The approver note and the report no longer get rules, counts or
  the second model in their prompts, because clients read them.
- **Contact details are found by code**, for Pursue and Qualify Further: the public text and
  links already collected, then at most one search and one page read. Only a shared address
  on the company's own domain, word for word; never a person's, never guessed. Uploaded
  files are not read for this.
- **Drafts and contact details are for signed-in people only**, also on public samples. edge
  never sends an email.
- **Plain questions** (`edge/first_call.py`) put the subject inside the sentence, or quote it there
  when its grammar fits no form. Each kind has its own line on what the answer shows.
- **One count of research:** only searches and page reads that worked are counted on the page.

## Rejected
- One call for the whole page: one bad line would lose all of them, and the input does not
  fit the free plan's tokens per minute.
- Letting the writer state the outcome or pick the reasons: the outcome rules own both.
- Guessing `info@<domain>`: an address nobody published.

## Limits
- Older analyses have no written lines, agent notes or contact details: they use plain lines
  made by code. Runs from before decision 0012 show "Not recorded".
- A written line passing the checks can still be clumsy; the facts beside it are the proof.
- Another company with nearly the same name and domain could pass the domain check.
