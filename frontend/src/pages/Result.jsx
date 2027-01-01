import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import Dialog from '../components/Dialog'
import { Icon, NotProven, Proven } from '../components/Icon'
import { ErrorState } from '../components/States'
import { AGENT_ICONS } from '../lib/agents'
import { useSession } from '../lib/backend'
import { OUTCOMES, countWord, plural, safeUrl, secondsBetween, sentence, shortDate, siteName } from '../lib/format'
import { answerWords, conditionWords, holdWords, matchTitle, plainText, reasonWords, statusWord } from '../lib/plain'
import { failureText } from '../lib/api'
import { useApi } from '../lib/useApi'

// The result of a finished run (design: Main.dc.html). Everything comes from the stored
// run: the outcome and its rule, the cross-check, the Researcher's record, the reasons,
// the first-call questions and the agents' times. Nothing is invented; a missing value
// hides its part or says it was not recorded.

const reduced = () => typeof window !== 'undefined' && window.matchMedia?.('(prefers-reduced-motion: reduce)').matches

// One honest headline per outcome, true for every rule that can lead to it.
export function headline(outcome, org, principal) {
  const o = org || 'The prospect'
  const p = principal || 'your company'
  const rule = outcome?.rule
  switch (outcome?.outcome) {
    case 'Pursue':
      return ['Worth pursuing now.', `${o} has a stated priority that ${p} meets in full, a current sign that it is buying, and no deal-breaker was found.`]
    case 'Qualify Further':
      return ['Worth a conversation. Not proven yet.', `Nothing rules ${o} out, but something the outcome needs is still open. The items below say what.`]
    case 'Monitor':
      return ['A fit, but not the right time yet.', `${p} meets a stated priority of ${o}, but nothing confirms that ${o} is buying now.`]
    case 'Do Not Pursue':
      if (rule === 1) return ['Not a fit.', 'A deal-breaker was proven.']
      if (rule === 3) return ['Not a fit.', `None of ${o}\u2019s needs match what ${p} offers.`]
      return ['Not a fit.', 'A deal-breaker was proven, or none of the needs match.']
    case 'Insufficient Evidence':
      return ['Not enough evidence to judge.', `No need of ${o} could be verified from the sources collected.`]
    default:
      return null
  }
}

// ── evidence strength gauge (centre 200,200, radius 140) ──
function pt(p) {
  const a = Math.PI * (1 - p / 100)
  return [200 + 140 * Math.cos(a), 200 - 140 * Math.sin(a)]
}
function arc(p0, p1) {
  const [x0, y0] = pt(p0)
  const [x1, y1] = pt(p1)
  return `M${x0.toFixed(1)} ${y0.toFixed(1)} A140 140 0 0 1 ${x1.toFixed(1)} ${y1.toFixed(1)}`
}
const BANDS = [
  ['Low', 0, 49.4, [84, 84, 'end']],
  ['Medium', 50.6, 79.2, [274, 54, 'start']],
  ['High', 80.8, 100, [356, 149, 'start']],
]

export function Gauge({ strength, rejectedMatches, run }) {
  if (!strength || strength.percent == null) {
    return (
      <div className="gauge">
        <h2 className="h-sm">Evidence strength</h2>
        <p className="gauge-none">Not measured</p>
        <p className="gauge-note">{strength?.reason ? plainText(strength.reason, run) : 'This run has no record of it.'}</p>
      </div>
    )
  }
  const p = Math.max(0, Math.min(100, strength.percent))
  return (
    <div className="gauge">
      <h2 className="h-sm">Evidence strength</h2>
      <svg viewBox="0 0 400 216" role="img" aria-label={`Evidence strength ${p} percent, ${strength.band}`} className="gauge-svg">
        {BANDS.map(([n, a, b]) => (
          <path key={`bg${n}`} d={arc(a, b)} fill="none" stroke="#DCE0EA" strokeWidth="24" />
        ))}
        {BANDS.map(([n, a, b], i) =>
          p > a ? <path key={`f${n}`} d={arc(a, Math.min(p, b))} fill="none" stroke="#14121F" strokeWidth="24" pathLength="100" strokeDasharray="100 100" className={`g${Math.min(i, 2)}`} /> : null,
        )}
        {BANDS.map(([n, , , [x, y, anchor]]) => (
          <text key={`t${n}`} x={x} y={y} textAnchor={anchor} fontSize="17" fontWeight={n === strength.band ? 700 : 400} fill={n === strength.band ? '#14121F' : '#565268'}>
            {n}
          </text>
        ))}
        <g className="needle" style={{ transform: `rotate(${(p * 1.8).toFixed(1)}deg)`, transformOrigin: '200px 200px' }}>
          <path d="M200 194 L88 200 L200 206 Z" fill="#FF4D2E" />
        </g>
        <circle cx="200" cy="200" r="11" fill="#14121F" />
      </svg>
      <p className="gauge-pc num">{p}%</p>
      <p className="gauge-note">
        The second model confirmed {strength.confirmed} of {strength.total} claims.
        {rejectedMatches > 0 && ` It rejected ${countWord(rejectedMatches, false)} ${plural(rejectedMatches, 'match', 'matches')}.`} This measures proof, not the chance of winning {run?.org_name || 'the prospect'}.
      </p>
    </div>
  )
}

// ── sources: names and links, never their text ──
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

function Quote({ text }) {
  return (
    <p className="q">
      <span className="hl">{text}</span>
    </p>
  )
}

function SourceLine({ src, extra }) {
  if (!src && !extra) return null
  return (
    <p className="src">
      {src?.url ? (
        <a href={src.url} target="_blank" rel="noopener noreferrer nofollow">
          {src.label}
        </a>
      ) : (
        src?.label
      )}
      {src && extra ? ', ' : ''}
      {extra}
    </p>
  )
}

const strip = (t) => String(t || '').replace(/^(Confirmed|Not supported):\s*/, '')

function itemOf(m, id) {
  if (!m || !id) return null
  if (String(id).startsWith('timing:')) return (m.timing?.signals || [])[Number(String(id).slice(7))] || null
  return [...(m.needs || []), ...(m.requirements || []), ...(m.services || [])].find((x) => x.id === id) || null
}

// One row per item: what is proven first, then what is not, the deciding blocker first.
export function claimRows(run) {
  const m = run.need_matrix
  const r = run.reasons || {}
  const services = Object.fromEntries((m?.services || []).map((s) => [s.id, s]))
  const rows = []
  const used = new Set()
  for (const g of r.go_ahead || []) {
    const it = itemOf(m, g.item)
    let title = it?.statement || plainText(strip(g.text), run)
    let sub = ''
    let quote = it?.quote
    let extra = ''
    if (g.kind === 'need') {
      sub = it?.found_by === 'researcher' ? 'Found by the Researcher' : it?.kind === 'stated_priority' ? 'A stated priority' : 'Mentioned in passing'
    } else if (g.kind === 'match') {
      const s = services[it?.match?.service_id]
      title = s ? matchTitle(s.statement, it?.statement) : plainText(strip(g.text), run)
      sub = `${it?.match?.label || 'A'} match, confirmed`
      quote = s?.quote || quote
    } else if (g.kind === 'timing') {
      title = g.statement || title
      sub = g.month ? 'Dated within the timing window' : 'No date stated'
      extra = g.month || ''
    } else if (g.kind === 'requirement' && String(g.claim_id || '').endsWith(':seller')) {
      sub = `${run.principal_name || 'Your company'} meets it, confirmed`
    }
    let sourceId = it?.source_id || g.source_id
    if (g.kind === 'deal_breaker' && g.item === 'size') {
      const size = run.outcome?.deal_breakers?.size
      sub = 'Company size, confirmed'
      quote = size?.quote || quote
      sourceId = size?.source_id || sourceId
    }
    const key = `${g.kind}|${g.item}`
    if (used.has(key)) continue
    used.add(key)
    const src = g.kind === 'match' ? null : sourceOf(run, sourceId)
    rows.push({ key, proven: true, title, sub, quote, src, extra })
  }
  for (const l of r.left_out || []) {
    if (l.kind !== 'need') continue
    const it = itemOf(m, l.item)
    const priority = it?.kind === 'stated_priority'
    rows.push({
      key: `left|${l.item}`,
      proven: true,
      title: it?.statement || plainText(strip(l.text), run),
      sub: priority ? 'Real priority, no match yet' : 'Real need, no match yet',
      quote: it?.quote,
      src: sourceOf(run, it?.source_id || l.source_id),
    })
  }
  for (const h of r.hold_back || []) {
    rows.push({
      key: `hold|${h.item}|${h.text}`,
      proven: false,
      title: holdWords(h, run),
      sub: h.deciding ? 'This holds the outcome back' : h.basis === 'cross_check' ? 'Not proven yet' : 'Still open',
      why: h.why ? plainText(h.why, run, { model: true }) : null,
      whyBy: h.why && h.basis === 'cross_check' ? 'Finding of the second model' : '',
    })
  }
  return rows
}

function Claims({ run }) {
  const rows = claimRows(run)
  if (!rows.length) {
    const r = run.reasons
    return (
      <p className="muted" style={{ marginTop: 20 }}>
        {r?.reason || 'This run has no claims to show.'}
      </p>
    )
  }
  return (
    <ul className="claims">
      {rows.map((c) => (
        <li key={c.key} className="row">
          <span style={{ paddingTop: 1 }}>{c.proven ? <Proven size={26} label="Proven" /> : <NotProven size={26} label="Not proven" />}</span>
          <div>
            <h3 className="row-h wrap-any">{c.title}</h3>
            {c.sub && <p className="row-s">{c.sub}</p>}
          </div>
          <div className="prf">
            {c.quote ? (
              <>
                <Quote text={c.quote} />
                <SourceLine src={c.src} extra={c.extra} />
              </>
            ) : c.why ? (
              <>
                <p className="why wrap-any">{c.why}</p>
                {c.whyBy && <p className="src">{c.whyBy}</p>}
              </>
            ) : (
              <SourceLine src={c.src} extra={c.extra} />
            )}
          </div>
        </li>
      ))}
    </ul>
  )
}

// ── the Researcher's path ──
const DIRECTION = { oppose: 'Looked for evidence against it', outdated: 'Searched for signs the plan was dropped' }

function researchSteps(research, row, run) {
  const steps = (research?.steps || []).map((s) => {
    const check = s.check?.answer ? ` Check: ${answerWords(s.check.answer).toLowerCase()}.` : ''
    if (s.rejected) return { icon: 'refused', did: 'Stopped by a rule', got: `A rule stopped it: ${plainText(s.rejected, run)}.`, tone: 1 }
    if (s.action === 'search') {
      return { icon: 'search', did: DIRECTION[s.direction] || 'Searched', got: `${s.query ? `\u201c${s.query}\u201d.` : ''}${check}`.trim() || 'No query recorded.', tone: 0 }
    }
    if (s.action === 'read_page') {
      const site = siteName(safeUrl(s.url))
      return { icon: 'article', did: 'Read an article', got: `${site ? `On ${site}.` : ''}${check}`.trim() || 'Page read.', tone: 0 }
    }
    if (s.action === 'read_docs') {
      return { icon: 'doc', did: 'Read your company documents', got: `${s.query ? `\u201c${s.query}\u201d.` : ''}${check}`.trim() || 'Documents read.', tone: 0 }
    }
    if (s.action === 'finish') return { icon: 'flag', did: 'Finished', got: 'It said it had what it needed.', tone: 0 }
    return { icon: 'search', did: sentence(String(s.action || 'Step')), got: check.trim(), tone: 0 }
  })
  const before = research?.outcome_before?.outcome
  const after = research?.outcome_after?.outcome
  const added = (research?.added || []).length
  const addedText = added ? `${countWord(added)} ${plural(added, 'finding')} added.` : ''
  if (row === 'changed_outcome') {
    steps.push({ icon: 'flag', did: 'Changed the outcome', got: `${addedText} ${sentence(before)} became ${lowerOutcome(after)}.`.trim(), tone: 2 })
  } else if (row === 'found_new') {
    steps.push({ icon: 'flag', did: 'Added findings', got: `${addedText} The outcome stayed ${lowerOutcome(after || before)}.`.trim(), tone: 2 })
  } else if (row === 'found_nothing_new') {
    steps.push({ icon: 'flag', did: 'Found nothing new', got: `The outcome stayed ${lowerOutcome(after || before)}.`, tone: 0 })
  }
  return steps
}
const lowerOutcome = (o) => (o ? String(o).toLowerCase() : 'as it was')

function researchRow(research) {
  if (!research) return null
  if (research.status !== 'completed') return research.status
  const before = research.outcome_before?.outcome
  const after = research.outcome_after?.outcome
  if (before && after && before !== after) return 'changed_outcome'
  return (research.added || []).length || (research.disputes || []).length ? 'found_new' : 'found_nothing_new'
}

function ResearchPath({ run }) {
  const research = run.research
  const row = researchRow(research)
  const steps = useMemo(() => researchSteps(research, row, run), [research, row, run])
  const [k, setK] = useState(() => (reduced() ? Math.max(0, steps.length - 1) : 0))
  const [play, setPlay] = useState(() => !reduced() && steps.length > 1)
  const track = useRef(null)
  useEffect(() => {
    if (!play) return undefined
    const t = setInterval(() => setK((x) => (x + 1) % steps.length), 3000)
    return () => clearInterval(t)
  }, [play, steps.length])
  useEffect(() => {
    const e = track.current
    if (e && e.scrollWidth > e.clientWidth) e.scrollLeft = 60 + k * 185 - e.clientWidth / 2
  }, [k])

  if (!research) return null
  if (row !== 'changed_outcome' && row !== 'found_new' && row !== 'found_nothing_new') {
    const title = row === 'skipped' ? 'The Researcher was skipped' : row === 'failed' ? 'The research failed' : `Research: ${statusWord(row)}`
    const tail = row === 'failed' ? ' The first outcome stands.' : ''
    return (
      <section className="dark-band">
        <div className="pad">
          <h2 className="h-lg">{title}</h2>
          <p className="band-got" style={{ marginTop: 16 }}>
            {(research.reason ? `${sentence(plainText(research.reason, run)).replace(/\.$/, '')}.` : 'No reason was recorded.') + tail}
          </p>
        </div>
      </section>
    )
  }
  const title = row === 'changed_outcome' ? 'How the Researcher changed the outcome' : row === 'found_new' ? 'What the Researcher found' : 'The Researcher found nothing new'
  const ys = steps.map((s, i) => (s.tone === 1 ? 214 : s.tone === 2 || (i === steps.length - 1 && row !== 'found_nothing_new') ? 40 : 120))
  const width = Math.max(1232, 120 + (steps.length - 1) * 185)
  const cur = steps[k] || steps[0]
  return (
    <section className="dark-band">
      <div className="pad">
        <div className="band-head">
          <h2 className="h-lg">{title}</h2>
          {steps.length > 1 && (
            <button type="button" className="btn-ghost" onClick={() => setPlay(!play)}>
              <Icon name={play ? 'pause' : 'play'} />
              {play ? 'Pause' : 'Play'}
            </button>
          )}
        </div>
        <div className="trk" ref={track}>
          <div style={{ position: 'relative', width, height: 262 }}>
            <svg viewBox={`0 0 ${width} 262`} aria-hidden="true" style={{ position: 'absolute', inset: 0, width, height: 262 }}>
              <path d={`M0 214 H${width}`} stroke="#3A364A" strokeWidth="1" strokeDasharray="3 7" />
              {steps.slice(1).map((_, j) => {
                const i = j + 1
                const x0 = 60 + (i - 1) * 185
                const x1 = 60 + i * 185
                return (
                  <path
                    key={i}
                    d={`M${x0} ${ys[i - 1]} H${x0 + 71} L${x1 - 71} ${ys[i]} H${x1}`}
                    fill="none"
                    stroke={i <= k ? '#FF4D2E' : '#3A364A'}
                    strokeWidth="4"
                    strokeLinejoin="round"
                    style={{ transition: 'stroke .5s' }}
                  />
                )
              })}
            </svg>
            {steps.map((s, i) => {
              const on = i === k
              const was = i <= k
              const c = s.tone === 1 ? '#FF9DAE' : '#FFFFFF'
              return (
                <button
                  key={i}
                  type="button"
                  className="pin"
                  aria-label={`Step ${i + 1}: ${s.did}${s.tone === 1 ? ' (stopped by a rule)' : ''}`}
                  aria-pressed={on}
                  onClick={() => {
                    setK(i)
                    setPlay(false)
                  }}
                  style={{
                    left: 60 + i * 185 - 26,
                    top: ys[i] - 26,
                    borderColor: !was ? '#5A566B' : s.tone === 2 ? '#FF4D2E' : c,
                    background: on ? (s.tone === 2 ? '#FF4D2E' : c) : '#14121F',
                    color: on ? '#14121F' : was ? c : '#A9A5B8',
                    transform: on ? 'scale(1.18)' : 'scale(1)',
                  }}
                >
                  <Icon name={s.icon} size={24} />
                </button>
              )
            })}
          </div>
        </div>
        <div className="band-step" aria-live="polite">
          <p className="st">{cur.did}</p>
          <p className="band-got wrap-any">{cur.got}</p>
        </div>
      </div>
    </section>
  )
}

// ── first-call questions, or what would change the outcome ──
function Questions({ run, outreach }) {
  const qs = outreach?.first_call_questions || []
  if (qs.length) {
    const changing = qs.some((q) => (q.changes || []).length)
    const n = countWord(qs.length)
    return (
      <section className="pad half sec">
        <h2 className="h-lg">
          {n} {plural(qs.length, 'question')} {changing ? 'that could change the outcome' : 'for the first call'}
        </h2>
        <ol className="qs">
          {qs.map((q) => (
            <li key={q.about}>
              <p className="q-text wrap-any">{plainText(q.question, run, { model: true })}</p>
              {(q.changes || []).map((c, i) => (
                <p key={i} className="q-change wrap-any">
                  {`If ${conditionWords(c.if, run)}, the outcome becomes `}
                  <strong>{sentence(c.outcome)}</strong>.
                </p>
              ))}
            </li>
          ))}
        </ol>
      </section>
    )
  }
  const could = (run.outcome?.could_change || []).filter((c) => c.if && c.outcome)
  if (!could.length) return null
  return (
    <section className="pad half sec">
      <h2 className="h-lg">What would change this</h2>
      <ol className="qs">
        {could.slice(0, 6).map((c, i) => (
          <li key={i}>
            <p className="q-change wrap-any" style={{ margin: 0 }}>
              {`If ${conditionWords(c.if, run)}, the outcome becomes `}
              <strong>{sentence(c.outcome)}</strong>.
            </p>
          </li>
        ))}
      </ol>
    </section>
  )
}

// ── agent time semicircle (centre 320,317.5, radius 262) ──
const PIECES = [
  ['company_analyst'],
  ['client_collector'],
  ['client_synthesizer'],
  ['scorer'],
  ['advocate', 'skeptic'],
  ['cross_check'],
  ['researcher'],
  ['auditor', 'reporter'],
  ['outreach_strategist'],
]
const PIECE_NAMES = {
  advocate: 'Advocate and Skeptic',
  auditor: 'Auditor and Reporter',
  cross_check: 'Second model',
  outreach_strategist: 'Outreach Strategist',
}

function piecesOf(run, stages) {
  const by = Object.fromEntries((run.agent_results || []).map((a) => [a.agent, a]))
  const cc = (stages || []).find((s) => s.key === 'cross_check')
  const first = (stages || []).map((s) => s.started_at).filter(Boolean).sort()[0]
  const out = []
  const ready = secondsBetween(run.started_at, first)
  if (ready != null && ready > 0) out.push({ key: 'ready', name: 'Getting ready', secs: ready, what: 'Waiting for the first agent', icon: 'pause', grey: true })
  for (const ids of PIECES) {
    const id = ids[0]
    if (id === 'cross_check') {
      if (cc?.duration_seconds > 0) out.push({ key: id, name: 'Second model', secs: cc.duration_seconds, what: 'Judged the claims', icon: 'checks' })
      continue
    }
    const a = by[id]
    if (!a || !(a.duration_seconds > 0)) continue
    const names = ids.map((x) => by[x]?.name).filter(Boolean)
    const what = ids.map((x) => by[x]?.result).filter(Boolean)
    out.push({ key: id, name: PIECE_NAMES[id] || names.join(' and ') || a.name, secs: a.duration_seconds, what: plainText([...new Set(what)].join('. '), run), icon: AGENT_ICONS[id] || 'doc' })
  }
  return out
}

function semi(a0, a1) {
  const p = (a) => [320 + 262 * Math.cos((a * Math.PI) / 180), 317.5 - 262 * Math.sin((a * Math.PI) / 180)]
  const [x0, y0] = p(a0)
  const [x1, y1] = p(a1)
  return `M${x0.toFixed(1)} ${y0.toFixed(1)} A262 262 0 0 1 ${x1.toFixed(1)} ${y1.toFixed(1)}`
}

function AgentTime({ run, stages }) {
  const pieces = useMemo(() => piecesOf(run, stages), [run, stages])
  const start = useMemo(() => {
    if (researchRow(run.research) === 'changed_outcome' && pieces.some((p) => p.key === 'researcher')) return 'researcher'
    const agents = pieces.filter((p) => !p.grey)
    return agents.length ? agents.reduce((a, b) => (b.secs > a.secs ? b : a)).key : null
  }, [pieces, run.research])
  const [sel, setSel] = useState(null)
  const chosen = sel || start
  if (!pieces.length) return null
  const total = pieces.reduce((s, p) => s + p.secs, 0)
  const work = pieces.filter((p) => !p.grey).reduce((s, p) => s + p.secs, 0)
  const gap = pieces.length > 1 ? 1.2 : 0
  const span = 180 - gap * (pieces.length - 1)
  let a = 180
  const arcs = pieces.map((p) => {
    const w = (span * p.secs) / total
    const d = semi(a, a - w)
    a -= w + gap
    return { ...p, d }
  })
  const cur = pieces.find((p) => p.key === chosen) || pieces[0]
  return (
    <section className="pad sec">
      <h2 className="h-lg">{Math.round(work)} seconds of agent work</h2>
      <div className="arcg">
        <div style={{ position: 'relative', minWidth: 0 }}>
          <svg viewBox="0 0 640 340" role="img" aria-label="Share of the run taken by each agent" style={{ display: 'block', width: '100%', height: 'auto' }}>
            {arcs.map((p, i) => {
              const on = p.key === cur.key
              return (
                <path
                  key={p.key}
                  className="sg"
                  d={p.d}
                  fill="none"
                  stroke={on ? '#FF4D2E' : p.grey ? '#C9CDDA' : '#14121F'}
                  strokeWidth={on ? 72 : 52}
                  style={{ transition: 'stroke .3s, stroke-width .3s', animationDelay: `${(i * 0.09).toFixed(2)}s` }}
                />
              )
            })}
          </svg>
          <div className="arc-mid" aria-live="polite">
            <p className="an num">
              {Math.round(cur.secs)}
              <span> s</span>
            </p>
            <p className="arc-name">{cur.name}</p>
            {cur.what && <p className="arc-what wrap-any">{cur.what}</p>}
          </div>
        </div>
        <ol className="agl">
          {pieces.map((p) => {
            const on = p.key === cur.key
            return (
              <li key={p.key}>
                <button type="button" className="agb" aria-pressed={on} onClick={() => setSel(p.key)} onMouseEnter={() => setSel(p.key)} style={{ fontWeight: on ? 700 : 400 }}>
                  <span className={`agb-i${on ? ' on' : ''}${p.grey ? ' grey' : ''}`}>
                    <Icon name={p.icon} size={20} />
                  </span>
                  <span style={{ flex: 1 }}>{p.name}</span>
                  <span className="num">{Math.round(p.secs)} s</span>
                </button>
              </li>
            )
          })}
        </ol>
      </div>
    </section>
  )
}

// ── quotes held up and the sources behind the run ──
function Sources({ evidence }) {
  const s = evidence?.summary || {}
  const by = evidence?.sources_by_kind || {}
  const web = Object.entries(by)
    .filter(([k]) => k.startsWith('web_'))
    .reduce((n, [, v]) => n + v, 0)
  const groups = [
    ['news', by.news || 0, 'News items'],
    ['web', web, 'Web topics'],
    ['pages', by.research_page || 0, 'Pages read'],
    ['client', by.client_doc || 0, 'Prospect documents'],
    ['principal', by.principal_doc || 0, 'Your documents'],
  ].filter(([, n]) => n > 0)
  const total = groups.reduce((n, [, v]) => n + v, 0)
  if (!s.total && !total) return null
  return (
    <section className="pad half sec sec-end" style={{ alignItems: 'end' }}>
      <div>
        {s.total ? (
          <>
            <h2 className="h-lg">
              {s.verified} of {s.total} quotes held up
            </h2>
            <p className="lead-s">
              Code checked each one against its source, word for word.
              {s.dropped ? ` ${s.dropped} failed and ${s.dropped === 1 ? 'was' : 'were'} left out.` : ' None failed.'}
            </p>
          </>
        ) : (
          <h2 className="h-lg">No quotes were recorded</h2>
        )}
      </div>
      {total > 0 && (
        <div>
          <h2 className="h-sm" style={{ marginBottom: 24 }}>
            Built on {total} {plural(total, 'source')}
          </h2>
          <div className="discs disc-row" aria-hidden="true">
            {groups.map(([k, n], i) => (
              <div key={k} className={`disc${k === 'pages' ? ' disc-or' : ''}`} style={{ '--b': `${Math.round(50 * Math.sqrt(n))}px`, animationDelay: `${(i * 0.12).toFixed(2)}s` }} />
            ))}
          </div>
          <div className="discs disc-labels">
            {groups.map(([k, n, label]) => (
              <p key={k} style={{ '--b': `${Math.round(50 * Math.sqrt(n))}px` }}>
                <strong className="num">{n}</strong>
                {label}
              </p>
            ))}
          </div>
        </div>
      )}
    </section>
  )
}

// ── the error log (safe rows only: time, stage, agent, type, message) ──
export function ErrorRows({ rows }) {
  if (!rows.length) return <p className="muted">No errors were recorded.</p>
  return (
    <ol className="errlog">
      {rows.map((r, i) => (
        <li key={i}>
          <p className="num muted">
            {shortDate(r.timestamp)}
            {r.stage ? ` \u00b7 ${r.stage}` : ''}
            {r.agent ? ` \u00b7 ${r.agent}` : ''}
          </p>
          <p className="wrap-any">
            {r.error_type ? `${r.error_type}: ` : ''}
            {r.message}
          </p>
        </li>
      ))}
    </ol>
  )
}

function ErrorLog({ runId, open, onClose }) {
  const { data, error, loading, reload } = useApi(`/api/runs/${encodeURIComponent(runId)}/errors`, { skip: !open })
  return (
    <Dialog open={open} onClose={onClose} labelledBy="errlog-h">
      <div className="dlg-body">
        <h2 id="errlog-h" className="h-sm">
          Error log
        </h2>
        {loading && <p className="muted">Loading the error log.</p>}
        {error && <ErrorState error={error} onRetry={reload} />}
        {data && <ErrorRows rows={data.errors || []} />}
        <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'flex-end', gap: 10, marginTop: 20 }}>
          {data && (data.errors || []).length > 0 && (
            <Link to={`/runs/${encodeURIComponent(runId)}/errors`} className="btn btn-sm">
              <Icon name="download" />
              Download as PDF
            </Link>
          )}
          <button type="button" className="btn btn-sm" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </Dialog>
  )
}

function DecisionButton({ run }) {
  const { signedIn } = useSession()
  const id = encodeURIComponent(run.run_id)
  if (run.status === 'awaiting_approval') {
    return signedIn ? (
      <Link to={`/runs/${id}/decision`} className="btn btn-dark btn-lg">
        Make your decision
        <Icon name="arrow" />
      </Link>
    ) : null
  }
  if (run.status === 'approved' && signedIn) {
    return (
      <Link to={`/runs/${id}/decision`} className="btn btn-dark btn-lg">
        Send to Zoho
        <Icon name="arrow" />
      </Link>
    )
  }
  if (run.status === 'completed' || run.status === 'rejected') {
    return (
      <Link to={`/runs/${id}/decision`} className="btn btn-lg">
        See the decision
        <Icon name="arrow" />
      </Link>
    )
  }
  return null
}

function CheckNotice({ cc }) {
  const status = cc?.check_status
  if (!cc) return null
  if (status === 'Cross-checked') return null
  const text =
    status === 'Partly cross-checked'
      ? 'Partly cross-checked: the second model did not judge every claim. Claims it did not judge are not counted as confirmed.'
      : 'Not cross-checked: the second model did not judge the claims, so this run cannot reach Pursue.'
  return (
    <p className="notice" role="note">
      {text}
    </p>
  )
}

export default function Result({ run }) {
  const runId = run.run_id
  const outreach = useApi(`/api/runs/${encodeURIComponent(runId)}/outreach`, { skip: !run.outcome })
  const progress = useApi(`/api/runs/${encodeURIComponent(runId)}/progress`)
  const [errorsOpen, setErrorsOpen] = useState(false)
  const closeErrors = useCallback(() => setErrorsOpen(false), [])

  const outcome = run.outcome
  const head = headline(outcome, run.org_name, run.principal_name)
  const failed = run.status === 'failed'
  const stopped = run.status === 'stopped'
  const rejectedMatches = (run.reasons?.hold_back || []).filter((h) => h.kind === 'match' && h.basis === 'cross_check').length
  const hasErrors = (run.errors || []).length > 0 || (run.recovered_errors || []).length > 0
  const v1 = !outcome && run.scoring

  let title = head?.[0]
  let sub = head?.[1]
  if (!head) {
    title = stopped ? 'Stopped' : failed ? 'The analysis stopped' : v1 ? 'Scored with rubric v1' : 'No outcome was recorded'
    sub = stopped
      ? 'This analysis was stopped before it finished, so it has no outcome.'
      : failed
      ? failureText(run.failure) || run.error_message || 'A step failed. What was found before it is shown below.'
      : v1
        ? `This run was made before outcomes replaced scores.${run.scoring.score != null ? ` Its weighted score was ${run.scoring.score}.` : ' Its weighted score was not recorded.'}`
        : 'This run has no stored outcome.'
  }

  return (
    <>
      <section className="pad hero">
        <div>
          <p className="who">
            <strong>{run.org_name}</strong>
            {run.principal_name ? ` as a client for ${run.principal_name}` : ''}
          </p>
          <h1 className="verdict">{title}</h1>
          <p className="hero-sub">{sub}</p>
          {outcome?.reason && (
            <p className="hero-rule">
              Rule {outcome.rule}: {reasonWords(outcome.reason, run)}
            </p>
          )}
          <div className="hero-btns">
            <DecisionButton run={run} />
            {hasErrors && (
              <button type="button" className="btn btn-lg" onClick={() => setErrorsOpen(true)}>
                <Icon name="errorDoc" />
                Error log
              </button>
            )}
          </div>
          {outcome?.outcome && (
            <ol className="track" aria-label="Outcome">
              {OUTCOMES.map((o) => {
                const on = o === outcome.outcome
                return (
                  <li key={o} className={on ? 'on' : undefined} aria-current={on ? 'true' : undefined}>
                    <span aria-hidden="true" />
                    {sentence(o)}
                  </li>
                )
              })}
            </ol>
          )}
          <CheckNotice cc={run.cross_check} />
        </div>
        {outcome && <Gauge strength={run.evidence_strength} rejectedMatches={rejectedMatches} run={run} />}
      </section>

      <ResearchPath run={run} />

      {(run.reasons || run.need_matrix) && (
        <section className="pad sec">
          <h2 className="h-lg">What is proven, and what isn&rsquo;t</h2>
          <Claims run={run} />
        </section>
      )}

      <Questions run={run} outreach={outreach.data} />
      <AgentTime run={run} stages={progress.data?.stages} />
      <Sources evidence={run.evidence} />
      {!run.evidence && <div style={{ height: 96 }} />}

      {hasErrors && <ErrorLog runId={runId} open={errorsOpen} onClose={closeErrors} />}
    </>
  )
}
