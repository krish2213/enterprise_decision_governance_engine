# Phase E1 — Deploy spike on Render: owner checklist

Goal: find out, with one real run, whether the backend fits Render's free instance (512 MB, 0.1 CPU) before the UI is built. The site stays private: actions need the access code, and there is no frontend yet.

You do the account steps. Secrets go only into the Render dashboard, never into chat, screenshots, the repo or `.env.example`. Wherever this says **stop**, stop and tell Claude before going on.

Host screens change. If a button or label is not where this says, look for the nearest match. If you're unsure, stop and ask.

## 0. Before you start (10 min)
- [ ] `main` contains this branch (`deploy-spike`) merged. Render deploys `main`.
- [ ] **Gemini key for the deployment.** In AI Studio, create a new Google project (for example `edge-prod`) and a key in it. Check that the project is on the Free tier with no billing. Note its limits for `gemini-3.5-flash-lite` and `gemini-embedding-001` with today's date.
- [ ] **Serper key**: the rotated one (the old key was exposed in a screenshot).
- [ ] **Access code** for the deployment, different from your local one:
  ```
  python -c "import secrets; print(secrets.token_urlsafe(18))"
  ```
  Keep it in your password manager.

## 1. Neon (database), about 5 min
1. Sign up at neon.tech, using GitHub or email. **Stop if it asks for a payment card.**
2. Create a project:
   - Name: `edge`.
   - Region: **AWS Asia Pacific (Singapore)**, the same region as Render.
   - Postgres version: the default.
3. Open **Connect**, choose the `neondb` database, and turn **Connection pooling off**. This gives the direct connection string (no `-pooler` in the host name). EDGE keeps at most a few connections of its own, so it does not need Neon's pooler.
4. Copy the string **with the password in it**. The password sits between `user:` and `@`. If the dialog shows it as `****`, click **Show password** first, or use the copy button, which copies the full string. It looks like `postgresql://user:password@ep-....ap-southeast-1.aws.neon.tech/neondb?sslmode=require`. Paste it straight into Render in step 3. Do not save it anywhere else.

## 2. Render (backend), about 10 min plus a 10–15 min build
1. Sign up at render.com with GitHub. Give Render access to the `B2B_Agent` repository only.
2. Choose **New → Blueprint**, select the repository, branch `main`. Render reads `render.yaml`: one free web service, `edge-api`, in Singapore.
3. Check that the plan shows **Free**. **If any step asks for a payment card, stop**: hard rule 1 says to ask first.

## 3. Secrets (in the same Blueprint form, or later under the service's Environment tab)
Render asks for the four values `render.yaml` leaves blank:

| Name | Value |
|---|---|
| `DATABASE_URL` | the Neon string from step 1 |
| `GEMINI_API_KEY` | the deployment key from step 0 |
| `SERPER_API_KEY` | the rotated Serper key |
| `EDGE_ACCESS_CODE` | the deployment access code |

Everything else comes from `render.yaml`. Leave `EDGE_CRM_MODE=off`: Zoho comes in Phase G.

Click **Apply** or **Deploy**. The first build installs CrewAI and the other packages, which takes several minutes.

## 4. First start
- [ ] **Logs:** the build succeeds and the service shows **Live**. If the log says `EDGE did not start: ...`, a setting is missing. Copy that one line, which contains no secrets, to Claude.
- [ ] **Your service URL** is at the top of the service page, for example `https://edge-api-xxxx.onrender.com`. It is not secret.
- [ ] From the repo folder on your laptop:
  ```
  python scripts/remote_run.py --url https://edge-api-xxxx.onrender.com wake
  ```
  Expected: `awake after N s: {'database': 'ok', 'status': 'ok'}`, followed by the version.

## 5. Principal document (once)
```
python scripts/remote_run.py --url https://edge-api-xxxx.onrender.com principal
```
- It asks for the access code; nothing is shown while you type.
- It uploads the synthetic `inputs/flamexfoods_doc.txt`, which costs a few embedding calls.
- Expected: `uploaded and indexed successfully`.

## 6. One real run (about 2–5 min, around 20 Gemini calls and a few Serper credits)
```
python scripts/remote_run.py --url https://edge-api-xxxx.onrender.com run
```
- It uses the synthetic Burger King / FlameX Foods pair and prints each agent as it starts.
- At the end it prints:
  - the status, which should be `awaiting_approval`;
  - the wall time;
  - Gemini calls per node and Serper credits;
  - claims verified;
  - **memory**: the container peak, the number Render enforces.
- Keep Render's **Metrics** tab open during the run as a second view of memory and CPU. If the service restarts, Render's **Events** tab says whether it ran out of memory.

## 7. Cold start
1. Leave the service alone for **20 minutes**. Render's free instance sleeps after about 15 minutes without requests.
2. Run `wake` again. The `awake after N s` figure is the cold-start time.
3. Do this twice if you can. The time varies.

## 8. Client-IP check (`EDGE_TRUSTED_PROXIES=1`)
```
python scripts/remote_run.py --url https://edge-api-xxxx.onrender.com proxy-check
```
1. It sends 6 wrong codes, each pretending to come from a different IP. **Expected: `OK`.**
   - The last attempt is refused with 429, so a client cannot pick its own IP.
   - Your IP is then blocked for 15 minutes. That's expected.
2. Then switch your laptop to a **phone hotspot** and run `proxy-check` once more.
   - Its first status must be **401, not 429**. 429 would mean all visitors share one limit.
   - It blocks the hotspot IP for 15 minutes too.

## 9. Send Claude the results
Paste the console output of steps 4–8. It contains no keys or codes. Also send what Render's Metrics tab showed at the run's peak. Claude records the figures in `DEPLOYMENT.md`.

| Measure | Result | Date |
|---|---|---|
| Build time | | |
| Cold start (`wake`), 1st and 2nd | | |
| Run wall time | | |
| Gemini calls per run (per node) | | |
| Serper credits per run | | |
| Claims verified / total | | |
| Container memory peak (MB, of 512) | | |
| Render Metrics peak memory / CPU | | |
| `proxy-check` direct / hotspot | | |
| Gemini limits of the deployment project | | |

## 10. If something does not fit
- **Out of memory, or the run dies mid-way:** do not change settings. Send the Events entry and the log lines around it. The options are to run the tool server in-process or to resume runs from the last stored stage (PLAN.md, Phase E1). You choose; neither is built in advance.
- **A run over about 10 minutes:** fine for now (the UI polls, which keeps the service awake), but record it.
- **`proxy-check` says NOT OK:** tell Claude. The value changes in `render.yaml`, not in the dashboard, because a Blueprint sync would overwrite a dashboard edit.

## 11. After the spike
- **Leave the service running.** It sleeps when idle and costs nothing. Phase G puts Vercel in front of it.
- **The access code stays private** until Phase G. You will create a separate judges' code then.
- **Neon keeps the data.** Leave the run in place: it becomes the first real past run that visitors see read-only.
