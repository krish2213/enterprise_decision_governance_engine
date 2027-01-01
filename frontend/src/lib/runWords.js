// Plain words for one run in a list, from stored fields only.

export const ACTIVE = ['queued', 'running']

// Status after the outcome: who has to act, or what happened.
export function runStatus(run, signedIn = true) {
  switch (run.status) {
    case 'queued':
    case 'running':
      return 'Running'
    case 'failed':
      return 'Failed'
    case 'stopped':
      return 'Stopped'
    case 'awaiting_approval':
      return signedIn ? 'Waiting for you' : 'Waiting for a decision'
    case 'approved':
      return 'Approved'
    case 'rejected':
      return 'Rejected'
    case 'completed':
      if (run.crm_status === 'success') return 'Sent to Zoho'
      if (run.crm_status === 'skipped' || run.crm_status === 'off') return 'Finished without sending'
      return 'Approved'
    default:
      return ''
  }
}

// "December 2026" in the viewer's time zone (the month a run was made).
export function monthOf(iso) {
  const d = new Date(iso || '')
  return Number.isNaN(d.getTime()) ? 'Date not recorded' : d.toLocaleDateString('en-GB', { month: 'long', year: 'numeric' })
}

// Runs (newest first) as [month, runs] groups, in order.
export function byMonth(runs) {
  const out = []
  for (const r of runs) {
    const m = monthOf(r.created_at)
    if (!out.length || out[out.length - 1][0] !== m) out.push([m, []])
    out[out.length - 1][1].push(r)
  }
  return out
}
