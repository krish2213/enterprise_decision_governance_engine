import { Download } from 'lucide-react'
import { Link } from 'react-router-dom'

import Loading from '../components/Loading'
import PageFailure from '../components/PageFailure'
import Status from '../components/Status'
import { longDate, sentence } from '../lib/format'
import { conditionWords, holdWords, plainText, reasonWords } from '../lib/plain'
import { sourceOf } from '../lib/sources'
import { useApi } from '../lib/useApi'
import { ErrorRows, Gauge, claimRows, headline } from './Result'

// The PDFs: the final report (design: Report1 and Report2), and the error log. Each is a
// page laid out for A4 print; "Download PDF" opens the browser's print dialog, where
// "Save as PDF" makes the file. Only stored data, no code, keys or whole documents.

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
  const outreach = useApi(`/api/runs/${id}/outreach`)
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
  const questions = outreach.data?.first_call_questions || []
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
                  {plainText(q.question, r, { model: true })}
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
