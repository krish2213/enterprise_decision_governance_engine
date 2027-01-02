import { api, noAnswer } from './api'
import { ANSWER_MS } from './waits'

// A decision, or finishing without syncing, is sent once. When no answer comes, or another
// tab was faster, the saved state is read before anything else: what was saved is shown, and
// only a decision that was not saved can be sent again.

const SAVE_MS = 20_000
const AGAIN_MS = 1000

const wait = (ms) => new Promise((r) => setTimeout(r, ms))

// Resolves with the analysis as it is now. `done(now)`: whether that step is behind it.
export async function saveOnce(run, action, body, done = (now) => now.status !== run.status) {
  const path = `/api/runs/${encodeURIComponent(run.run_id)}`
  const moved = (now) => now && done(now)
  try {
    return (await api(`${path}/${action}`, { method: 'POST', body, timeout: SAVE_MS })).run
  } catch (error) {
    if (moved(error.body?.run)) return error.body.run
    if (!noAnswer(error)) throw error
    for (let i = 0; i < 3; i++) {
      const now = await api(path, { timeout: ANSWER_MS }).catch(() => null)
      if (moved(now)) return now
      if (!now || !now.final?.decision || run.final?.decision) break // nothing was saved
      await wait(AGAIN_MS) // saved, and the next step is on its way
    }
    throw error
  }
}
