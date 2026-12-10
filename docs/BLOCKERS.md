# Blockers and owner questions

Each entry: what is blocked, why, and the default applied in this unattended session.

## B1 — `.env` present in the working folder
- Found `.env` in the repo root. Per the brief it was **not read or printed**. It is git-ignored and not tracked.
- Default applied: left untouched. Owner: confirm it holds only development keys and is never copied into images or commits.

## B2 — `.venv` vs existing `venv/`
- The brief says create `.venv` if none is active. An existing `venv/` already has the full stack.
- Default applied: reused `venv/` (see run log). Owner: on a fresh Linux clone, create a new venv and install from `requirements.txt` + `requirements-dev.txt`; that fresh install was **not** verified this session (offline).
