# EDGE — Plan and status

Read `CLAUDE.md` first. Hosting: `DEPLOYMENT.md`. Why things are as they are: `docs/decisions/`. Measured live runs: `docs/live-runs.md`. Open questions: `docs/BLOCKERS.md`. The detailed history of each phase is in git (this file before 2026-12-26).

## First release (v2.0)
- **In:** live runs behind an access code; all 8 agents (7 CrewAI and the Researcher); LangGraph workflow with an approval step; real Zoho CRM push (India) after approval; Postgres (Neon) in production, SQLite locally; UI screens Home, New analysis, Run, Review, Approval, read-only Audit log; CI; Vercel + Render free + Neon; README with measured facts.
- **Dropped:** replay-only public mode, the mock CRM in deployments (test fake only), the 30-pair labelled evaluation, local Docker.
- **No accuracy claims:** there are no owner-written labels, so only measured facts are reported.
- **After v2:** the owner plans to enter the Dubai Chamber Digital "Create AI Agent" competition; rules and deadline not recorded yet.

## Done
| Phase | What | Where |
|---|---|---|
| 0 | v1 frozen on tag `v1.0.0` and branch `release/v1.x`; `docs/v1-known-limitations.md` | — |
| 1–3, 5a | Hygiene, run-scoped repository with Alembic, evidence verification, review step, CI | PRs up to #5 |
| A | Plan redrafted for a live MVP (decisions 0005–0008) | `plan-live-mvp` |
| B | Fits Render's 512 MB: Gemini embeddings, chunks in the database, Postgres driver, waitress, `render.yaml` | `render-ready` |
| C | LangGraph: analyse → approval interrupt → CRM push, checkpointed by `run_id` | PR #23 |
| D | Zoho per-push OAuth, India only, token revoked after the push | `zoho-oauth-india` |
| E | Access code, wrong-code rate limit, daily run cap, one run at a time | `access-and-public-safety` |
| E1 | Deploy spike: live on Render + Neon (2026-12-22) | `deploy-spike` |
| E2 | Qualification outcome (decision 0012): numbered-sentence citations, need matrix, six ordered rules, code-step review | `agent-depth` |
| E3 | Groq cross-check, what could change the outcome, first-call questions, override, supplier requirements (rubric 4), six synthetic prospects | `decision-aids` |
| E4 | The Researcher (decision 0014), with fixes after five live runs | `phase-f-ui` |
| F (part) | Design system, wake-up strip, app shell, Home (real runs, sharing labels); v1 wizard, `recharts` and PDF export removed | `phase-f-ui` |
| — | Outreach rests on verified items; outreach by run; 24-hour search cache; CRM mode before approval; Researcher step times | `fix-backend-round-2` |
| — | Runs private by default, public samples (decision 0015) | `fix-backend-round-2` |
| — | Data for the UI: progress, audit across runs, safe error log, open items, source links, run figures, evidence strength, Zoho lead id | `ui-data` |
| F | The approved design (owner, 2026-12-27): sign in, runs, new analysis, run in progress, result, decide, send to Zoho, finished, audit log, loading and small states; final report, audit log and error log as A4 PDFs through print; `frontend/vercel.json` | `new-ui` |

## Not built yet
### Phase E4 leftovers
- [ ] Cap on embedding calls per run (counted today, not capped).
- [x] Live runs with the Researcher reading pages: 9e8f54a9 and f36ea40d each read 2 pages and confirmed a finding; in f36ea40d the outcome moved from Insufficient Evidence to Qualify Further (cached answers).
- [ ] Record those runs' Gemini calls, Serper credits (scrape cost, BLOCKERS B18) and peak memory in `docs/live-runs.md`.
- [ ] Small evaluation of the Researcher (about 10 saved cases). Needs owner labels for "wrong flip"; never invented.

### Phase F — UI screens
Built on branch `new-ui` (2026-12-27) from the approved design. Still to do:
- [ ] Compare every screen with the design pictures in a browser at 1440, 768 and 390 px (no browser was available while building).
- [ ] A keyboard-only run-through and a screen-reader pass on a real browser.
- [ ] Print the final report, audit log and error log from Chrome and check the A4 pages (no cut rows, page numbers).

**Accept:** `npm run build` is clean, a keyboard-only run-through works, no unused dependencies.

### Phase G — Go live and hand in
- [ ] Owner: Vercel project `edge-business`; Zoho API Console client (zoho.in) with redirect `https://edge-business-delta.vercel.app/api/crm/zoho/callback`; Zoho custom fields if the Free edition allows them (B16).
- [x] `frontend/vercel.json` written (2026-12-27, not deployed).
- [ ] `EDGE_TRUSTED_PROXIES` checked through Vercel with `proxy-check`; runbook.
- [ ] Smoke on the live URLs: one full run from a sleeping backend, approve, the first real Zoho push (closes B6 and B16); confirm the Zoho lead-link format, then return the link.
- [ ] Competition: judges' access code (rotated after), a recorded walkthrough, the write-up once the owner supplies the rules.
- [ ] README: live URL and an architecture diagram.

**Accept:** the full flow works on `edge-business-delta.vercel.app` from a sleeping backend, and the README matches the implemented behaviour.

## Optional backlog (not in v2.0)
Tracing (Langfuse or Phoenix), Promptfoo injection tests, SSE progress, release pipeline, resuming a run from its last stage, v1 baseline run, Docling for PDF tables, running the tools in-process.

Retired by decision 0012: score calibration, the weighted rubric, the rebuttal round, the Gemini self-judge claim check.
