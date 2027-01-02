// Plain words for one analysis in a list, from stored fields only.
import { reasonWords } from './plain'

export const ACTIVE = ['queued', 'running']
export const DECIDED = ['approved', 'completed', 'rejected']
export const NOT_RECORDED = 'Not recorded'

// Why it has this outcome: the written line, for an older analysis the saved reason in
// plain words, or '' when none was saved.
export const whyWords = (run) => run.why || (run.outcome_reason ? reasonWords(run.outcome_reason, run) : '')
