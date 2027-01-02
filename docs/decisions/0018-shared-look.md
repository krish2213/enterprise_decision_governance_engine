# 0018: One set of shared pieces for the new pages

Date: 2027-01-01. Owner's decision (part 2 of 9 of the new pages, "the shared look").
The design approved on 1 January 2027 (`edge-design/`, not in git) replaces the one of
27 December 2026.

## Choice
- **Icons** come from `lucide-react` 1.98.0 (ISC), by name, 16 px or larger, stroke 2. One
  component draws every status mark and one draws the edge mark. The only other drawn
  graphics are the agent map's lines and the agent chart on the result page (the evidence
  gauge went with the print report, decision 0022);
  `tests/test_css_names.py` fails if another file draws its own.
- **The name edge** in text is set in Outfit 700 (`@fontsource/outfit` 6.0.1, OFL).
- **Waiting.** A sleeping server keeps its own screen. Every other wait uses one screen,
  filled only with fixed words or a confirmed public quote that is already loaded. Opening
  an analysis from inside edge keeps the page, with a thin line under the header, until its
  data is there.
- **Failures.** One component for a server error, no internet and an address that leads
  nowhere. A missing and a private analysis read the same. A server that does not answer
  goes back to the waking screen, then is tried every 30 seconds while the page is visible.
- **A 500 names its analysis** (`run_id`) to a signed-in person, so the page can link to
  that analysis's error log. Visitors get neither `run_id` nor `error_id`.
- **The bell** counts analyses waiting for a decision. It reloads on a page change, when the
  tab is shown and after a decision, never on a timer.
- **Phones** see one screen that asks for a bigger one, and never wake the server. A phone
  is a touch screen whose shorter side is under 600 px, never a narrow window. Everything
  else is laid out from 768 px.

## Rejected
- Our own icon paths: each page had started to draw its own version of the same mark.
- React Router's loaders for the thin line: they need its data router, so every route would
  have to be rewritten.
- Deciding by window width what is a phone: a narrow laptop window would lose the app.
