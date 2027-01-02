# 0022 — The report PDF made on the server, and the Zoho lead record (owner, 2027-01-02)

## The lead record
- **Short and for people.** The Description is the outcome, one reason, up to three confirmed
  and three open lines, and who approved it. Lines are at most 80 characters. No company
  name, employee number, question, quote, score, code or run id.
- **Built once, as data** (`lead_parts` in `edge/lead_text.py`). The text is made from it, so
  the preview, Zoho and the PDF cannot differ. A sent lead saves the exact fields, these
  parts and the time.
- **A person's reason stays whole** when they changed the outcome.
- **Written lines are checked again** (`edge/client_words.py`): one that names how edge works is
  replaced by a plain line. "AI", "model" and "agent" pass only when the saved facts use them,
  because they can be either company's own business.

## One place for the words
- `edge/decision_words.py` gives the final decision and the Zoho status for every case. The
  PDF, Prospects, past analyses, the Result and Finished use it.
- **The real Zoho status wins.** An approved Monitor, Insufficient Evidence or Do Not Pursue
  can still be sent today, so it reads "Pending" while it waits for the sign-in and "Not
  proceeded" once nothing was sent.
