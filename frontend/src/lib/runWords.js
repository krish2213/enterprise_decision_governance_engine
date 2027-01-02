// Plain words for one analysis in a list, from stored fields only.
import { reasonWords } from './plain'

export const ACTIVE = ['queued', 'running']
export const DECIDED = ['approved', 'completed', 'rejected']
export const NOT_RECORDED = 'Not recorded'

// Why it has this outcome: the written line, for an older analysis the saved reason in
// plain words, or '' when none was saved.
export const whyWords = (run) => run.why || (run.outcome_reason ? reasonWords(run.outcome_reason, run) : '')

// One quote for the loading screen, from an analysis that is already loaded: it proves an
// answer, and it comes from a public source, never from an uploaded file. Timing first.
const PUBLIC = /^(web_\w*|news|research_page)(:|$)/
const MAX_QUOTE = 240 // longer than this does not fit the screen; never cut a quote

export function confirmedQuote(run) {
  const good = (run?.result?.answers || []).filter((a) => a.state === 'good' && a.quote && a.quote.length <= MAX_QUOTE && PUBLIC.test(a.source?.source_id || ''))
  const a = good.find((x) => x.key === 'timing') || good.find((x) => x.key !== 'fit')
  return a ? { quote: a.quote, source: a.source.label, date: a.source.extra } : null
}
