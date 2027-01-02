# 0023 — Calm waits, Decide, the Zoho sync and Finished (owner, 2027-01-02)

## Waits
- **One place for the times** (`frontend/src/lib/waits.js`): movement where something waits after
  300 ms, the loading screen only after 2 seconds, then for at least 3 seconds, one per action.
- **Small actions never show it**: search, filters, panels, claims, drafts, copy, the PDF.
- **An answer carries the analysis as it is now**, so the page never asks twice. With no answer in
  time the page reads the saved state first, so a saved decision is shown and not sent again.
- **The server warms up** after it starts: the workflow engine, its checkpointer and the PDF module.
  A request over 2 seconds is logged with its route, time and number of database calls.
- **Fewer database calls**, counted on SQLite: opening an analysis 8 (was 38), an approval 26 (was 39), of
  which 23 are queries and the rest begin or end a transaction.

## Decide
- Nothing is decided with one click. A reason is at most 50 words and 400 characters, needed for
  Change and Reject; the page and the server both check it. Older, longer reasons show in full.
- A decision is final and works once. A second tab gets the saved decision.
- **Only Pursue and Qualify Further can reach Zoho.** The server refuses the rest at every Zoho step.
  This replaces the note in 0022 that other approved outcomes could still be sent.

## The sync (`edge/sync.py`)
- **One background job** after the sign-in, so the callback returns at once and the page asks for the
  saved progress every second. Each result is saved before the next step: lead, report, token.
- **Look first, then write.** Zoho's search also finds longer names, so code compares the whole name,
  ignoring case and spaces; of several, the last changed one. A found lead is updated by its ID
  without Last Name, Lead Status and Lead Source. Otherwise it is created, with the duplicate check
  on Company. Rejected: upsert alone, which would overwrite the team's own entries.
- **A saved lead ID ends creating** for that analysis. After that only the report can be attached.
- **The token** is in memory only, revoked at the end also after a failure. An unexpected error is
  logged as its type and place, never its text, because that can hold the token.
- **A restart** in the middle ends as Try again, or Attach again when the lead is there. The list of
  running jobs is in memory, which is enough for one server process.
- **Scopes:** `ZohoCRM.modules.leads.CREATE`, `.UPDATE`, `.READ`, `ZohoCRM.modules.attachments.CREATE`,
  `ZohoSearch.securesearch.READ`, `ZohoCRM.users.READ`.
- **The link to a lead** is built in one place (`ZOHO_LEAD_URL`) and needs no organisation number.
- The mock CRM adapter is gone; tests use `tests/fake_zoho.py`.

## Left out of the design
- The small picture of the report is a drawn sheet with the company name, not its real first page.
- The lead's name is not repeated on the Sync page: it is the company's name.

## Not verified
Nothing here has run against the real Zoho: the search, the attachment, revoking an access token and
the scopes are checked on the first real sync (`docs/BLOCKERS.md` B6).
