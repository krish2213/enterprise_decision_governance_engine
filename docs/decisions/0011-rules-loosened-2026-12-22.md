# 0011 — Three hard rules loosened by the owner (2026-12-22)

**Context.** After the deploy spike (Phase E1), the owner reviewed the hard rules in CLAUDE.md while planning better scoring (Phase E2).

**Decisions.**
1. **Version policy (rule 4).**
   - *Before:* keep `mcp` below 2.0 and pin CrewAI to a 1.15.x release. CrewAI was actually pinned at 1.11.0, so the rule and the pin disagreed (`docs/BLOCKERS.md` B3).
   - *Now:* use the latest CrewAI, `crewai-tools` and `mcp` releases that pass the full test suite, including the real MCP stdio test, and the live smoke run, then pin them exactly. No major-version cap in advance.
   - *Why:* a fixed cap blocks fixes without evidence of a problem. The tests and the smoke run are the compatibility check.
2. **Second LLM provider (rule 6).**
   - *Before:* Groq and AutoGen were removed in Phase 5a and stayed out.
   - *Now:* Groq (free tier) is allowed as a second provider, for example to judge Gemini's claims with a different model family or to spread calls across two quotas. Its calls are counted and cached like Gemini's. AutoGen stays out.
   - *Why:* the Gemini free quota (about 500 requests a day) limits extra review steps, and a different model family avoids Gemini judging its own claims.
   - *Still to check before first use:* Groq's free-tier limits and its terms for a public site. Adding its package needs approval with its licence (rule 3).
3. **Data sent to the LLM (rule 11).**
   - *Before:* only synthetic or public data, because on free tiers the provider may use inputs and outputs to improve its products, and humans may review them.
   - *Now:* the requester may upload any client documents they have; that choice and its privacy risk are the requester's (owner's decision for the MVP). Keys, passwords and other credentials are never sent to an LLM.
   - *Removed with it:* the planned "public or synthetic only" notice on the input form, and the matching lines in DEPLOYMENT.md, README.md and docs/configuration.md.
   - *Kept:* uploads still need the access code, are size- and type-limited, are wrapped as untrusted data (rule 8), and are deleted with the run's retention.

**Alternatives rejected.** Keeping the caps until a formal compatibility review: no such review is planned, and it would leave known fixes uninstalled. Keeping the data rule with a per-upload consent box: the owner chose to own the risk for the MVP instead.

**Supersedes** the synthetic-data notice item in 0009.
