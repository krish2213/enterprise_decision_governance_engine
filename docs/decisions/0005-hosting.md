# 0005 — Hosting: Vercel (frontend) + Render free (backend) + Neon (database)

**Date checked:** 2026-12-21. Sources: the owner's screens (Render "New Web Service" compute step; Hugging Face "Create Space" SDK step) and the owner's research of official pages (Vercel Hobby limits, Neon pricing). Re-check before relying on any figure.

**Decision.**
- **Frontend:** Vercel Hobby, project `edge-business` (`edge-business.vercel.app`). Static React build; `/api/*` rewritten to the backend so the browser stays on one origin (no CORS, no third-party cookies, one fixed Zoho redirect URI).
- **Backend:** Render free web service, built from GitHub on Render's servers (no local Docker). Seen on screen: $0, 0.1 CPU, 512 MB RAM, spins down after inactivity, no persistent disk, no SSH, scaling or one-off jobs. No card was asked up to the instance-type step; the final deploy click is unchecked.
- **Database:** Neon free Postgres: no card, 1 GB per project, never paused or deleted for inactivity; compute scales to zero after 5 minutes and wakes on the next query.
- **Server:** waitress (pure Python, ZPL-2.1), one process, threads; runs are background threads, so no request has to last as long as a run.

**Consequences.**
- PyTorch must go (decision 0007). Measured on Windows: importing crewai + mcp + chromadb uses about 207 MB of private memory; adding sentence-transformers raises it to about 617 MB, over the 512 MB limit before a run even starts. The backend runs two Python processes (API and the MCP tool server).
- The first request after idle waits for Render to wake (about a minute, to be measured); the UI is designed around it (DEPLOYMENT.md section 4).
- Render's disk is wiped on restart, so all state, including document chunks and workflow checkpoints, lives in Neon.

**Alternatives rejected.**
- Hugging Face Docker Spaces: Docker and Gradio Spaces now need a paid PRO plan; only static Spaces are free.
- Vercel Functions for the pipeline: 300 s maximum duration on Hobby; runs take minutes; the backend's install is about 2.1 GB.
- Railway (0.5 GB RAM), PythonAnywhere free (100 CPU-seconds a day, 512 MB storage).
- Google Cloud Run, Fly.io, Oracle Cloud: need a payment card (hard rule 1).
- GitHub Actions as a backend: against GitHub's terms for Actions.
- The whole app on one host: Render's free service could serve the static build too, but the owner prefers the `vercel.app` address and Vercel's per-PR previews.

**Measured (Phase B, 2026-12-21, Windows, offline, `scripts/measure_memory.py`):** after removing PyTorch, the API process with the pipeline and CrewAI loaded uses 222 MB and the tool server 139 MB: a floor of 361 MB of 512. A real run adds agent conversations on top; Render's Linux figure is measured in Phase G.

**Risks.** 512 MB is tight with two processes. If a real run on Render goes over, the contingency (tool server in-process) is decided then, not pre-emptively. Render or Neon free terms may change: keep the repository layer and standard SQL so a move is a configuration change.

**Note (2026-12-29):** the live address is `edge-business-delta.vercel.app`, not `edge-business.vercel.app` as written above. The project is still called `edge-business`. This record is kept as written; `render.yaml`, `.env.example`, `DEPLOYMENT.md`, `PLAN.md` and `docs/configuration.md` use the live address.
