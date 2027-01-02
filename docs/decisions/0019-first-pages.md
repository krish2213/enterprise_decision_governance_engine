# 0019: One prospect per company and seller, and what its row shows

Date: 2027-01-02. Owner's decision (part 3 of 9 of the new pages: Sign in, Prospects, past
analyses, New analysis).

## Choice
- **One prospect** is one prospect name for one selling company. Capital letters and extra
  spaces are ignored; different spellings are never merged. An analysis with no seller saved
  is its own prospect.
- **The latest analysis** is the newest finished one. A newer one that is running or could not
  be completed shows as one line and never replaces it. Stopped analyses appear only in the
  audit log. The counts and the bell use the same latest analysis.
- **The meaning of an outcome** is one fixed sentence per outcome, kept on the server
  (`MEANINGS` in `edge/outcome.py`) and sent with each row. No model writes it.
- **"Lead updated"** shows only when Zoho's saved answer says so. Any other synced lead reads
  "Lead created".
- **Past analyses** open in a side panel, sorted by the server over all of them, not only
  the ones loaded.
- **How documents are handled** reads the size limit, the days files are kept and the models
  in use from `GET /api/settings`. If that fails the page says so and shows no number.
- **Our fonts load before the first draw**, for at most one second.

## Rejected
- Grouping by prospect name only: two sellers' analyses of one company have different needs
  matched and different results.
- Merging similar spellings: a wrong merge would hide an analysis.
- Showing the newest analysis whatever its state: a failed one would hide a good result.
- Sorting in the browser: with more than one page loaded it would order only a part.
- Writing the limits into the page: they would go wrong when the server's settings change.
