import { api, noAnswer } from './api'
import { ANSWER_MS } from './waits'

const same = (a, b) => String(a || '').trim().toLowerCase() === String(b || '').trim().toLowerCase()

// Starts an analysis and returns its id. Without an answer the saved state says whether it
// began, so it is never started twice.
export async function startAnalysis(body, org) {
  try {
    return (await api('/api/run', { method: 'POST', body, timeout: ANSWER_MS })).run_id
  } catch (error) {
    if (!noAnswer(error)) throw error
    const newest = await api('/api/runs?by=run&limit=1', { timeout: ANSWER_MS }).catch(() => null)
    const run = newest?.runs?.[0]
    if (run && ['queued', 'running'].includes(run.status) && same(run.org_name, org)) return run.run_id
    throw error
  }
}
