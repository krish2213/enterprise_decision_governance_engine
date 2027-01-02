// Plain words for what the backend stores with ids and codes (owner, 2026-12-29). Display
// only: stored data, rules and model prompts are untouched. An id such as N1, R2, S1 or
// timing:0 becomes the statement the run stored for it; a code such as not_found becomes
// words; "the principal" and "the client" become the run's names. A text whose shape is
// not known keeps its words, with only those swaps made.

import { plural, sentence } from './format'

// `checker` names the cross-check in sentences: Quality Assurance on every page; the printed
// report sets its own word on the run it passes.
export function namesOf(run) {
  return { org: run?.org_name || 'the prospect', principal: run?.principal_name || 'your company', checker: run?.checker || QA }
}

const QA = 'Quality Assurance'

// The cross-check's stored status and sentences about it, in the word people read.
export const checkWords = (text) =>
  String(text || '')
    .replace(/\bnot cross-checked\b/gi, (m) => cased(m, `not checked by ${QA}`))
    .replace(/\bpartly cross-checked\b/gi, (m) => cased(m, `partly checked by ${QA}`))
    .replace(/\bcross-checked\b/gi, (m) => cased(m, `checked by ${QA}`))
    .replace(/\b(?:the )?(?:cross-check|second model)\b/gi, QA)

const CHECKS = { size: 'company size', regulation: 'regulations', distress: 'financial distress' }
const GENERIC = { N: 'a need', R: 'a supplier requirement', S: 'a service' }
const STATUS = {
  not_found: 'no proof found',
  not_applicable: 'does not apply',
  not_met: 'not met',
  not_tried: 'not tried',
  unknown: 'not proven yet',
  disputed: 'disputed',
  proven: 'proven',
  clear: 'clear',
  met: 'met',
  confirmed: 'confirmed',
  refuted: 'refuted',
}
export const statusWord = (s) => STATUS[s] || String(s || '').replace(/_/g, ' ')

const DIRECTION_WORDS = {
  support: 'for evidence that supports it',
  oppose: 'for evidence against it',
  outdated: 'for signs the plan was dropped',
}

// The statement the run stored for an id, or null.
function lookup(run, id) {
  const base = String(id || '').replace(/:(match|seller)$/, '')
  const m = run?.need_matrix
  if (/^timing:\d+$/.test(base)) return m?.timing?.signals?.[Number(base.slice(7))]?.statement || null
  const all = [...(m?.needs || []), ...(m?.requirements || []), ...(run?.outcome?.requirements || []), ...(m?.services || [])]
  return all.find((x) => x.id === base)?.statement || null
}

// What an id is about, for use inside a sentence: the quoted statement when the run has
// it, otherwise a general word ("a need"), never the id.
export function itemWords(run, id) {
  const s = String(id || '')
  if (CHECKS[s]) return `the ${CHECKS[s]} check`
  if (s === 'priorities') return `${namesOf(run).org}\u2019s stated priorities`
  if (s === 'timing') return 'a current sign of buying'
  const st = lookup(run, s)
  if (st) return `\u201c${st}\u201d`
  if (s.startsWith('timing:')) return 'a timing signal'
  return (/^[NRS]\d+/.test(s) && GENERIC[s[0]]) || 'an item'
}

// Keeps a capital where the replaced words started a sentence.
export const capital = (words) => words.charAt(0).toUpperCase() + words.slice(1)
const cased = (match, words) => (/^[A-Z]/.test(match) ? capital(words) : words)

// Any stored text in plain words. `model` marks text a model wrote: there only ids the run
// knows are swapped, so a product name such as "S3" is left alone.
export function plainText(text, run, { model = false } = {}) {
  if (text == null) return ''
  const { org, principal, checker } = namesOf(run)
  // Inserted statements and names are parked, so later swaps never rewrite them.
  const kept = []
  const keep = (w) => {
    kept.push(w)
    return `\u0000${kept.length - 1}\u0000`
  }
  const item = (id) => keep(itemWords(run, id))
  let t = String(text).replace(/\u0000/g, '')
  t = t.replace(/\bitem (\S+) has a finding that counts only after its '(\w+)' search; run that search before finishing/g, (_, id, d) => `the finding on ${item(id)} counts only after a search ${DIRECTION_WORDS[d] || 'in the other direction'}, so it must run that search first`)
  t = t.replace(/\buntried item\(s\) (.+?) and budget remain/g, (_, ids) => `it had not tried ${ids.split(/,\s*/).map(item).join(', ')} and had budget left`)
  t = t.replace(/\bdirection must be ([a-z]+(?: or [a-z]+)*)/g, (_, ds) => `each search must look ${ds.split(' or ').map((d) => DIRECTION_WORDS[d] || d).join(' or ')}`)
  t = t.replace(/\[(N\d+|R\d+|S\d+|timing:\d+|priorities|size|regulation|distress|timing)\]/g, (_, id) => `(about ${item(id)})`)
  t = t.replace(/\btiming:\d+\b/g, (id) => (lookup(run, id) ? item(id) : model ? id : 'a timing signal'))
  t = t.replace(/\b([NRS]\d{1,2})(?::(?:match|seller))?\b/g, (all, id) => (lookup(run, id) ? item(id) : model ? all : GENERIC[id[0]]))
  t = t.replace(/\b[Dd]eal-breaker check (size|regulation|distress)\b/g, (m, c) => cased(m, `the ${CHECKS[c]} check`))
  t = t.replace(/\(EDGE_RESEARCH=off\)/g, 'on this server')
  t = t.replace(/\b(failed): [A-Z]\w*(?:Error|Exception|Timeout)\b/g, '$1')
  t = t.replace(/\bnot_found\b/g, 'no proof found')
  t = t.replace(/\bnot_applicable\b/g, 'does not apply')
  t = t.replace(/\bnot_met\b/g, 'not met')
  t = t.replace(/\bnot_tried\b/g, 'not tried')
  t = t.replace(/\bstated[_-]priority\b/g, 'stated priority')
  t = t.replace(/\bdeal_breaker\b/g, 'deal-breaker')
  t = t.replace(/\bread_page\b/g, 'page read')
  t = t.replace(/\bread_docs\b/g, 'document read')
  t = t.replace(/^Need matrix:/, 'Needs matched:')
  t = t.replace(/,\s*the client,/gi, '')
  t = t.replace(/\bthe principal\b/gi, (m) => keep(cased(m, principal)))
  t = t.replace(/\bthe seller\b/gi, (m) => keep(cased(m, principal)))
  t = t.replace(/\bthe client\b/gi, (m) => keep(cased(m, org)))
  t = checker === QA ? checkWords(t) : t.replace(/\bthe cross-check\b/gi, (m) => cased(m, checker))
  return t.replace(/\u0000(\d+)\u0000/g, (_, i) => kept[Number(i)])
}

// The fired rule's stored reason (edge/outcome.py _decide) in plain words.
export function reasonWords(reason, run) {
  const { org, principal, checker } = namesOf(run)
  const r = String(reason || '')
  let m
  if ((m = /^Proven: (.*)$/.exec(r))) {
    const parts = m[1].split(/, (?=size\b|regulation\b|distress\b|supplier requirement )/)
    const words = parts.map((p) => {
      const q = /^supplier requirement \S+ not met \((.*)\)$/.exec(p)
      if (q) return `${principal} does not meet the supplier requirement \u201c${q[1]}\u201d, with no plan`
      return CHECKS[p] ? `a ${CHECKS[p]} deal-breaker` : plainText(p, run)
    })
    return `Proven: ${words.join('; ')}.`
  }
  if ((m = /^(\d+) proven client need\(s\), (\d+) proven service\(s\)\.$/.exec(r))) {
    const n = Number(m[1])
    const s = Number(m[2])
    return `${n} proven ${plural(n, 'need')} of ${org}, ${s} proven ${plural(s, 'service')} of ${principal}.`
  }
  if ((m = /^All (\d+) need\(s\) are labelled None\.$/.exec(r))) {
    return `None of ${org}\u2019s needs matches what ${principal} offers.`
  }
  if ((m = /^Deal-breaker check\(s\) open: (.*)\.$/.exec(r))) {
    const names = m[1].split(/,\s*/).map((c) => CHECKS[c] || plainText(c, run))
    return `Deal-breaker ${plural(names.length, 'check')} not settled yet: ${names.join(', ')}.`
  }
  if ((m = /^Mandatory supplier requirement\(s\) unresolved: (.*)\.$/.exec(r))) {
    const items = [...m[1].matchAll(/(R\d+) \((\w+)\)/g)].map(([, id, st]) => (lookup(run, id) ? `${itemWords(run, id)} (${statusWord(st)})` : null))
    const known = items.filter(Boolean)
    const n = items.length || 1
    return known.length === items.length && known.length
      ? `${sentence(plural(n, 'supplier requirement'))} not settled yet: ${known.join('; ')}.`
      : `${n === 1 ? 'A supplier requirement is' : `${n} supplier requirements are`} not settled yet.`
  }
  if (r === 'No stated priority has a Direct match.') return `No stated priority of ${org} has a Direct match with ${principal}.`
  if (r === 'No Direct stated-priority match is confirmed by the cross-check.') return `${capital(checker)} has not confirmed a Direct match on a stated priority of ${org}.`
  if (r === 'No timing signal in the window is confirmed by the cross-check.') return `${capital(checker)} has not confirmed a current sign that ${org} is buying.`
  if ((m = /^No dated timing signal in the last (\S+) months\.$/.exec(r))) {
    return m[1] === 'None' ? `No dated sign that ${org} is buying now.` : `No dated sign in the last ${m[1]} months that ${org} is buying.`
  }
  return plainText(r, run)
}

// A could_change condition (edge/outcome.py could_change), read after "If ".
export function conditionWords(cond, run) {
  const { org, principal, checker } = namesOf(run)
  const c = String(cond || '')
  let m
  if ((m = /^(\S+) is cleared of its dispute$/.exec(c))) return `the dispute about ${itemWords(run, m[1])} is settled`
  if ((m = /^(\S+) \((?:disputed, )?(Unknown|Partial)\) is (?:checked and )?found (Direct|None)$/.exec(c))) {
    return `${itemWords(run, m[1])}, now ${m[2] === 'Unknown' ? 'an unknown' : 'a Partial'} match, is found to be ${m[3] === 'Direct' ? 'a Direct match' : 'no match'}`
  }
  if ((m = /^(\S+) \(Direct, passing mention\) is confirmed as a stated priority$/.exec(c))) return `${itemWords(run, m[1])} is confirmed as a stated priority of ${org}`
  if ((m = /^the (size|regulation|distress) check is found (clear|proven)$/.exec(c))) {
    return m[2] === 'proven' ? `a ${CHECKS[m[1]]} deal-breaker is proven` : `the ${CHECKS[m[1]]} check is found clear`
  }
  if ((m = /^a quoted headcount is below the minimum of (.+)$/.exec(c))) return `a quoted headcount for ${org} is below the minimum of ${m[1]}`
  if ((m = /^the seller is found to meet (\S+)$/.exec(c))) return `${principal} is found to meet the supplier requirement ${itemWords(run, m[1])}`
  if ((m = /^the seller is found not to meet (\S+), with no plan$/.exec(c))) return `${principal} is found not to meet the supplier requirement ${itemWords(run, m[1])}, with no plan`
  if ((m = /^the cross-check confirms (\S+)$/.exec(c))) return `${checker} confirms ${itemWords(run, m[1])}`
  if ((m = /^(timing:\d+) is dated inside the timing window$/.exec(c))) return `${itemWords(run, m[1])} is dated inside the timing window`
  if (c === 'a dated timing signal inside the window is found') return `a dated sign that ${org} is buying now is found`
  return plainText(c, run)
}

// "<service> for: <need>", the service without its final full stop.
export function matchTitle(service, need) {
  const s = String(service || '').trim().replace(/[\s.]+$/, '')
  return `${s} for: ${need || ''}`
}

const stripLead = (t) => String(t || '').replace(/^(Confirmed|Not supported):\s*/, '')

// One reasons.hold_back entry (edge/run_view.py) as a short title, built from its
// structured fields; its stored text only when the shape is not known.
export function holdWords(h, run) {
  const { org, principal, checker } = namesOf(run)
  const text = String(h?.text || '')
  const item = h?.item
  const st = lookup(run, item)
  if (h?.basis === 'rule') {
    if (h.kind === 'deal_breaker') {
      const w = CHECKS[item] || 'a deal-breaker'
      if (h.status === 'proven') return `Deal-breaker proven: ${w}`
      if (h.status === 'not_found') return `${sentence(w)}: no proof found`
      if (h.status === 'disputed') return `${sentence(w)} check is disputed`
      return `${sentence(w)} check not settled yet`
    }
    if (h.kind === 'requirement') {
      const what = st || text.split(': ').slice(1).join(': ') || 'not recorded'
      const how = /no stated plan/.test(text) ? `not met by ${principal}, with no plan` : h.status === 'unknown' ? 'not proven yet' : statusWord(h.status)
      return `Supplier requirement ${how}: ${what}`
    }
    if (h.kind === 'need_match') return `No stated priority of ${org} has a Direct match with ${principal}`
    if (h.kind === 'unconfirmed') {
      const what = st || 'not recorded'
      return /timing signal/.test(text) ? `Timing signal not confirmed by ${checker}: ${what}` : `Direct match not confirmed by ${checker}: ${what}`
    }
    if (h.kind === 'rule') return reasonWords(text, run)
  }
  if (h?.kind === 'match') {
    const need = (run?.need_matrix?.needs || []).find((n) => n.id === item)
    const svc = (run?.need_matrix?.services || []).find((s) => s.id === need?.match?.service_id)
    if (need && svc) return matchTitle(svc.statement, need.statement)
    if (need) return `A match for: ${need.statement}`
  }
  if (st && (h?.kind === 'need' || h?.kind === 'timing')) return st
  if (st && h?.kind === 'requirement') return String(h.claim_id || '').endsWith(':seller') ? `${principal} meets: ${st}` : st
  return plainText(stripLead(text), run)
}

// A Researcher check's one-word answer.
export const answerWords = (a) => sentence(statusWord(a))
