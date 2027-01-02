# 0022 — The report PDF made on the server, and the Zoho lead record (owner, 2027-01-02)

## The lead record
- **Short and for people.** The Description is the outcome, one reason, up to three confirmed
  and three open lines, and who approved it. Lines are at most 80 characters. No company
  name, employee number, question, quote, score, code or run id.
- **Built once, as data** (`lead_parts` in `edge/lead_text.py`). The text is made from it, so
  the preview, Zoho and the PDF cannot differ. A sent lead saves the exact fields, these
  parts and the time.
- **A person's reason stays whole** when they changed the outcome.
- **Written lines are checked again** (`edge/client_words.py`): a sentence that says how edge
  works is left out, and a line with nothing left gets a plain one. "AI", "model" and "agent"
  are refused only when they do edge's work, because they can be a company's own business.

## One place for the words
- `edge/decision_words.py` gives the final decision and the Zoho status for every case. The
  PDF, Prospects, past analyses, the Result and Finished use it.
- **The real Zoho status wins.** An approved Monitor, Insufficient Evidence or Do Not Pursue
  can still be sent today, so it reads "Pending" while it waits for the sign-in and "Not
  proceeded" once nothing was sent.

## The PDF
- **Made on the server with `reportlab` 5.2.0** (BSD; it brings `pillow`, MIT-CMU). Rejected:
  a headless browser (too large for 512 MB) and the browser's print dialog (the look and the
  page breaks depended on the reader's browser, and Zoho could not be sent the file).
- **Saved data only**, through `edge/result_view.py`. In memory, one at a time, never stored.
- **A client may read it.** Only the sentence that says how edge works is left out; a
  section goes when no sentence is left. Quotes and a
  person's own words are never changed.
- **Fonts** are static TTF files in `edge/assets/fonts`, made once by `scripts/make_fonts.py`
  from the `@fontsource` packages (OFL). Noto Sans fills in signs such as ₱. A letter neither
  has prints as "?", and an emoji is left out, so no empty box appears.
- **Logos** are drawn as shapes from the site's own SVG files; a test keeps the copies equal.
- **Older analyses** show fixed words where no written line, contact details or sent fields
  were saved.
- **Measured** on Windows with the API loaded (2027-01-02): a report with 45 findings took
  0.4 to 0.8 seconds and added about 13 MB the first time; 90 in a row levelled off about
  22 MB above the start. Render (Linux) was not measured.
