// A run's stored items and where each came from: names and links, never whole texts.
import { monthYear, safeUrl, siteName } from './format'

const KIND_WORDS = {
  news: 'News result',
  research_page: 'Page the Researcher read',
  client_doc: 'Prospect document',
  principal_doc: 'Your company documents',
}

export function sourceOf(run, sourceId) {
  if (!sourceId) return null
  const kind = String(sourceId).split(':')[0]
  const row = (run.sources || []).find((s) => s.source_id === sourceId)
  const link = row?.links?.[0]
  const url = safeUrl(link?.direct_url || link?.url)
  let label = KIND_WORDS[kind] || (kind.startsWith('web_') ? 'Web result' : 'Source')
  if (kind === 'news' && link?.publisher) label = link.publisher
  else if (kind === 'research_page' && url) label = siteName(url) || label
  return { label, url }
}

export function itemOf(m, id) {
  if (!m || !id) return null
  if (String(id).startsWith('timing:')) return (m.timing?.signals || [])[Number(String(id).slice(7))] || null
  return [...(m.needs || []), ...(m.requirements || []), ...(m.services || [])].find((x) => x.id === id) || null
}

const fromPublicSource = (id) => /^(web_\w*|news|research_page)(:|$)/.test(String(id || ''))
const MAX_QUOTE = 240 // longer than this does not fit the loading screen; never cut a quote

// One quote of an analysis that is already loaded: its claim was confirmed by the second
// model and it comes from a public source, never from an uploaded file. Dated ones first.
export function confirmedQuote(run) {
  const found = []
  for (const c of [...(run?.reasons?.go_ahead || []), ...(run?.reasons?.left_out || [])]) {
    if (c.kind === 'match' || String(c.claim_id || '').endsWith(':seller')) continue // the seller's own words
    const size = c.kind === 'deal_breaker' && c.item === 'size' ? run.outcome?.deal_breakers?.size : null
    const it = size || itemOf(run.need_matrix, c.item)
    if (!it?.quote || it.quote.length > MAX_QUOTE || !fromPublicSource(it.source_id)) continue
    found.push({ quote: it.quote, source: sourceOf(run, it.source_id).label, date: c.kind === 'timing' ? c.month || monthYear(it.date) : '' })
  }
  return found.find((q) => q.date) || found[0] || null
}
