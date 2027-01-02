// Plain words for one analysis in a list, from stored fields only.
import { reasonWords } from './plain'

export const ACTIVE = ['queued', 'running']
export const DECIDED = ['approved', 'completed', 'rejected']
export const NOT_RECORDED = 'Not recorded'

// Why it has this outcome: the written line, for an older analysis the saved reason in
// plain words, or '' when none was saved.
export const whyWords = (run) => run.why || (run.outcome_reason ? reasonWords(run.outcome_reason, run) : '')

function zohoWords(run) {
  if (run.status === 'rejected') return 'Not proceeded'
  switch (run.crm_status) {
    case 'success':
      return run.crm_action === 'updated' ? 'Lead updated' : 'Lead created'
    case 'failed':
      return 'Sync failed'
    case 'awaiting_crm_login':
      return 'Pending'
    case 'skipped':
    case 'off':
      return 'Not synced'
    default:
      return run.status === 'approved' ? 'Pending' : ''
  }
}

// The decision and what happened in Zoho: ["Approved", "Lead created"]; [] before one.
export function decisionWords(run) {
  if (!DECIDED.includes(run.status)) return []
  return [run.status === 'rejected' ? 'Rejected' : 'Approved', zohoWords(run)].filter(Boolean)
}
