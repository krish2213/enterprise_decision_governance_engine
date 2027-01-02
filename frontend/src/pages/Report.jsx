import { Download } from 'lucide-react'
import { Link } from 'react-router-dom'

import Loading from '../components/Loading'
import PageFailure from '../components/PageFailure'
import Status from '../components/Status'
import { countWord, longDate, plural, sentence, shortDate } from '../lib/format'
import { conditionWords, holdWords, matchTitle, plainText, reasonWords } from '../lib/plain'
import { itemOf, sourceOf } from '../lib/sources'
import { useApi } from '../lib/useApi'

// The PDFs: the final report (design: Report1 and Report2), and the error log. Each is a
// page laid out for A4 print; "Download PDF" opens the browser's print dialog, where
// "Save as PDF" makes the file. Only stored data, no code, keys or whole documents.

// One honest headline per outcome, true for every rule that can lead to it.
function headline(outcome, org, principal) {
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

function Gauge({ strength, rejectedMatches, run }) {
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
        {run?.checker ? 'The second model' : 'Quality Assurance'} confirmed {strength.confirmed} of {strength.total} claims.
        {rejectedMatches > 0 && ` It rejected ${countWord(rejectedMatches, false)} ${plural(rejectedMatches, 'match', 'matches')}.`} This measures proof, not the chance of winning {run?.org_name || 'the prospect'}.
      </p>
    </div>
  )
}

const strip = (t) => String(t || '').replace(/^(Confirmed|Not supported):\s*/, '')

// One row per item: what is proven first, then what is not, the deciding blocker first.
function claimRows(run) {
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
      whyBy: h.why && h.basis === 'cross_check' ? 'Finding of Quality Assurance' : '',
    })
  }
  return rows
}

// ── the error log (safe rows only: time, stage, agent, type, message) ──
function ErrorRows({ rows }) {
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

// A string for a CSS `content` value: quotes, backslashes and line breaks escaped.
const cssString = (t) => `"${String(t || '').replace(/[<>]/g, '').replace(/[\\"]/g, '\\$&').replace(/[\r\n]+/g, ' ')}"`

function PrintSetup({ footer }) {
  return (
    <style>{`@media print { @page { @bottom-left { content: ${cssString(footer)}; } } }`}</style>
  )
}

function Toolbar({ back, label }) {
  return (
    <div className="pad doc-bar no-print">
      <Link to={back}>{label}</Link>
      <button type="button" className="btn btn-orange" onClick={() => window.print()}>
        <Download size={20} />
        Download PDF
      </button>
    </div>
  )
}

function Mark({ ok, label }) {
  return (
    <span className="doc-mark">
      <Status is={ok ? 'confirmed' : 'notConfirmed'} size={22} />
      {label}
    </span>
  )
}

const CHECK_NAMES = { size: 'Company size', distress: 'Financial distress', regulation: 'Unsupported regulations' }

function SourceText({ src }) {
  if (!src) return null
  return (
    <p className="src">
      {src.label}
      {src.url ? `, ${src.url.replace(/^https?:\/\//, '').slice(0, 80)}` : ''}
    </p>
  )
}

function checkRow(name, c, run) {
  const status = c?.status
  let finding = ''
  if (name === 'size') {
    finding =
      c?.figure != null
        ? `${c.figure.toLocaleString('en-GB')} employees${c.minimum != null ? `, against a minimum of ${c.minimum}` : ''}`
        : status === 'unknown'
          ? 'The sources that could show it failed'
          : 'No headcount was quoted'
    if (c?.quote) {
      finding = (
        <>
          {finding}
          <div className="doc-cq">
            <p className="q">
              <span className="hl">{c.quote}</span>
            </p>
            <SourceText src={sourceOf(run, c.source_id)} />
          </div>
        </>
      )
    }
  } else if (name === 'distress') {
    finding = status === 'proven' ? `A dated sign of distress${c.date ? ` (${c.date})` : ''}` : status === 'unknown' ? 'The sources that could show it failed' : 'No proven sign of distress found'
  } else if (name === 'regulation') {
    finding = status === 'not_applicable' ? 'None set for this run' : status === 'proven' ? `${c.regulation} is required` : status === 'unknown' ? 'The sources that could show it failed' : 'None of the unsupported regulations is required'
  }
  const result = {
    clear: <Mark ok label="Clear" />,
    proven: (
      <span className="doc-mark">
        <Status is="failed" size={22} />
        Rules them out
      </span>
    ),
    unknown: <Mark label="Unknown" />,
    disputed: <Mark label="Disputed" />,
    not_found: <Mark label="No proof found" />,
    not_applicable: 'Does not apply',
  }[status] || sentence(String(status || 'Not recorded').replace(/_/g, ' '))
  return [CHECK_NAMES[name] || sentence(name), finding, result]
}

function decisionWords(run) {
  const f = run.final || {}
  const d = f.decision
  if (!d) return null
  const zoho = f.crm?.lead?.lead_id ? `Lead ${f.crm.lead.lead_id}` : f.crm?.text || 'Not sent'
  return {
    decision: d.decision === 'rejected' ? 'Rejected' : f.outcome?.changed ? `Approved as ${sentence(f.outcome.final)}` : 'Approved',
    by: [d.actor, longDate(d.created_at)].filter(Boolean).join(', ') || 'Not recorded',
    zoho,
    why: f.outcome?.changed ? f.outcome.override_reason : d.reason,
  }
}

export function ReportPage({ runId }) {
  const id = encodeURIComponent(runId)
  const run = useApi(`/api/runs/${id}`)
  if (run.error) return <PageFailure error={run.error} onRetry={run.reload} />
  if (!run.data) return <Loading process="report" />
  const r = { ...run.data, checker: 'the second model' }
  const o = r.outcome
  const m = r.need_matrix
  const head = headline(o, r.org_name, r.principal_name)
  const verdicts = Object.fromEntries((r.cross_check?.verdicts || []).map((v) => [v.id, v.supported]))
  const services = Object.fromEntries((m?.services || []).map((s) => [s.id, s]))
  const needs = (m?.needs || []).filter((n) => !n.unconfirmed)
  const checks = Object.entries(o?.deal_breakers || {})
  const quotes = claimRows(r).filter((c) => c.quote)
  const notProven = (r.reasons?.hold_back || []).map((h) => holdWords(h, r))
  const rejectedMatches = (r.reasons?.hold_back || []).filter((h) => h.kind === 'match' && h.basis === 'cross_check').length
  const could = (o?.could_change || []).filter((c) => c.if && c.outcome)
  const questions = r.result?.questions || []
  const dec = decisionWords(r)
  const status = { awaiting_approval: 'Waiting for a decision', approved: 'Approved', completed: 'Approved', rejected: 'Rejected', failed: 'Stopped with an error', stopped: 'Stopped' }[r.status] || sentence(r.status)
  const footer = `${r.org_name}${r.principal_name ? ` for ${r.principal_name}` : ''}, run ${String(r.run_id).slice(0, 8)}`
  const who = r.org_name
  const seller = r.principal_name || 'your company'

  return (
    <>
      <PrintSetup footer={footer} />
      <Toolbar back={`/runs/${id}`} label="Back to the result" />
      <article className="doc">
        <header className="doc-head">
          <img src="/brand/edge-logo-light.svg" alt="edge" style={{ height: 40, width: 'auto' }} />
          <p>
            {longDate(r.final?.decision?.created_at || r.started_at)}
            <br />
            {status}
          </p>
        </header>
        <p className="doc-kicker">Client compatibility report</p>
        <h1 className="doc-h1 wrap-any">
          {who}
          {r.principal_name ? ` as a client for ${r.principal_name}` : ''}
        </h1>

        <section className="doc-top keep">
          <div>
            <p className="doc-kicker">Outcome</p>
            <p className="doc-out">{o?.outcome ? sentence(o.outcome) : 'No outcome recorded'}</p>
            {head && <p className="doc-p">{`${head[0]} ${head[1]}`}</p>}
            {o?.reason && <p className="doc-small">{`Rule ${o.rule}: ${reasonWords(o.reason, r)}`}</p>}
          </div>
          {o && <Gauge strength={r.evidence_strength} rejectedMatches={rejectedMatches} run={r} />}
        </section>

        {needs.length > 0 && (
          <section className="keep-head">
            <h2 className="doc-h2">{`What ${who} needs, and what ${seller} offers`}</h2>
            <table className="doc-table">
              <thead>
                <tr>
                  <th scope="col">{`${who}\u2019s need`}</th>
                  <th scope="col">Closest service</th>
                  <th scope="col">Result</th>
                </tr>
              </thead>
              <tbody>
                {needs.map((n) => {
                  const s = services[n.match?.service_id]
                  return (
                    <tr key={n.id}>
                      <th scope="row" className="wrap-any">
                        {n.statement}
                        <span className="doc-small">{n.kind === 'stated_priority' ? 'Stated priority' : 'Mentioned in passing'}</span>
                      </th>
                      <td className="wrap-any">{s ? s.statement : `None (${n.match?.label || 'not matched'})`}</td>
                      <td>
                        <Mark ok={verdicts[n.id] === true} label={verdicts[n.id] === true ? 'Need proven' : 'Need not proven'} />
                        {s && <Mark ok={verdicts[`${n.id}:match`] === true} label={verdicts[`${n.id}:match`] === true ? `${n.match.label} match proven` : 'Match not proven'} />}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </section>
        )}

        {checks.length > 0 && (
          <section className="keep-head">
            <h2 className="doc-h2">{`Checks that could rule ${who} out`}</h2>
            <table className="doc-table">
              <thead>
                <tr>
                  <th scope="col">Check</th>
                  <th scope="col">Finding</th>
                  <th scope="col">Result</th>
                </tr>
              </thead>
              <tbody>
                {checks.map(([name, c]) => {
                  const [label, finding, result] = checkRow(name, c, r)
                  return (
                    <tr key={name}>
                      <th scope="row">{label}</th>
                      <td className="wrap-any">{finding}</td>
                      <td>{result}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </section>
        )}
        <p className="doc-small doc-note">
          Fixed rules chose the outcome from quoted evidence. No model scored the lead. A verified quote proves the words exist in the source; the second model&rsquo;s check is its opinion, not proof. A person makes the final decision.
        </p>

        {quotes.length > 0 && (
          <section className="keep-head">
            <h2 className="doc-h2 ruled">The evidence</h2>
            <ul className="doc-quotes">
              {quotes.map((q) => (
                <li key={q.key}>
                  <p className="q">
                    <span className="hl">{q.quote}</span>
                  </p>
                  <p className="src">
                    {q.src?.label || 'Source'}
                    {q.src?.url ? `, ${q.src.url.replace(/^https?:\/\//, '').slice(0, 80)}` : ''}
                    {q.extra ? `, ${q.extra}` : ''}
                  </p>
                </li>
              ))}
            </ul>
          </section>
        )}

        {notProven.length > 0 && (
          <section className="keep-head">
            <h2 className="doc-h2">What is not proven</h2>
            <ul className="doc-np">
              {notProven.map((t, i) => (
                <li key={i}>
                  <Status is="notConfirmed" size={22} label="Not proven" />
                  <span className="wrap-any">{t}</span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {could.length > 0 && (
          <section className="keep-head">
            <h2 className="doc-h2">What would change the outcome</h2>
            <ul className="doc-ul">
              {could.slice(0, 8).map((c, i) => (
                <li key={i} className="wrap-any">
                  {`If ${conditionWords(c.if, r)}, the outcome becomes `}
                  <strong>{sentence(c.outcome)}</strong>.
                </li>
              ))}
            </ul>
          </section>
        )}

        {questions.length > 0 && (
          <section className="keep-head">
            <h2 className="doc-h2">Ask on the first call</h2>
            <ol className="doc-ol">
              {questions.map((q) => (
                <li key={q.about} className="wrap-any">
                  {q.question}
                </li>
              ))}
            </ol>
          </section>
        )}

        <section className="keep">
          <h2 className="doc-h2">Decision</h2>
          {dec ? (
            <dl className="doc-dec">
              <div>
                <dt>Decision</dt>
                <dd>{dec.decision}</dd>
              </div>
              <div>
                <dt>Decided by</dt>
                <dd className="wrap-any">{dec.by}</dd>
              </div>
              <div>
                <dt>Zoho CRM</dt>
                <dd className="wrap-any">{dec.zoho}</dd>
              </div>
              {dec.why && (
                <div className="wide">
                  <dt>Reason</dt>
                  <dd className="wrap-any">{dec.why}</dd>
                </div>
              )}
            </dl>
          ) : (
            <p className="doc-p">No decision has been made yet.</p>
          )}
        </section>
        <p className="doc-foot no-screen-print">{footer}</p>
      </article>
    </>
  )
}

export function ErrorLogPage({ runId }) {
  const id = encodeURIComponent(runId)
  const run = useApi(`/api/runs/${id}`)
  const log = useApi(`/api/runs/${id}/errors`)
  const error = run.error || log.error
  const again = () => {
    if (run.error) run.reload()
    if (log.error) log.reload()
  }
  if (error) return <PageFailure error={error} onRetry={again} />
  if (!run.data || !log.data) return <Loading process="report" title="Preparing the error log" sub="Setting out what went wrong, without any code or keys." run={run.data} />
  const r = run.data
  const footer = `Error log: ${r.org_name}, run ${String(r.run_id).slice(0, 8)}`
  return (
    <>
      <PrintSetup footer={footer} />
      <Toolbar back={`/runs/${id}`} label="Back to the result" />
      <article className="doc">
        <header className="doc-head">
          <img src="/brand/edge-logo-light.svg" alt="edge" style={{ height: 40, width: 'auto' }} />
          <p>{longDate(new Date().toISOString())}</p>
        </header>
        <p className="doc-kicker">Error log</p>
        <h1 className="doc-h1 wrap-any">{r.org_name}</h1>
        <p className="doc-p">Each error with its time, step and a safe message. Code, keys and document text are never included.</p>
        <ErrorRows rows={log.data.errors || []} />
        <p className="doc-foot no-screen-print">{footer}</p>
      </article>
    </>
  )
}
