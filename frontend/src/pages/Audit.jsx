import { useMemo, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { Icon } from '../components/Icon'
import { ErrorState, StateBlock } from '../components/States'
import { clock, plural, sentence, shortDate } from '../lib/format'
import { plainText } from '../lib/plain'
import { useApi } from '../lib/useApi'

// Audit log (design: Audit.dc.html): choose a run, then its chain of who did what, when
// and why. Every line is built from the stored audit event; nothing is added for older
// runs that logged fewer events, and the page says so.

const FILTERS = [
  ['all', 'Everything'],
  ['person', 'People'],
  ['agents', 'Agents'],
  ['zoho', 'Zoho CRM'],
]
const inFilter = (f, source) => f === 'all' || (f === 'agents' ? source === 'agent' || source === 'system' : f === source)

const n = (x, one, many) => `${x ?? 0} ${plural(x ?? 0, one, many)}`

const LOGIN_FAILED = {
  cancelled: 'The Zoho sign-in was cancelled. Nothing was sent.',
  india_only: 'The Zoho account was not in the India data centre. Nothing was sent.',
  not_configured: 'Zoho is not set up on the server. Nothing was sent.',
  missing_code: 'Zoho returned no sign-in code. Nothing was sent.',
}

// [icon, title, text, who, style] for one stored event. style: 'person' (orange disc),
// 'zoho' (ink disc) or '' (outlined).
export function describe(e, run) {
  const d = e.detail || {}
  const who = e.actor || ''
  switch (e.event) {
    case 'run_started': {
      const seller = (d.seller_documents || []).length
      const client = (d.client_documents || []).length
      const docs = `${seller ? `With ${n(seller, 'company document')}` : 'With no company documents'}. ${client ? `${n(client, 'prospect document')}.` : 'No prospect documents.'}`
      return ['play', 'Run started', docs, who || 'Not recorded', 'person']
    }
    case 'first_outcome':
      return ['flag', `First outcome: ${sentence(d.outcome)}`, `Rule ${d.rule} applied.${d.check_status ? ` ${d.check_status}.` : ''}`, 'edge', '']
    case 'final_outcome':
      return ['flag', `Final outcome: ${sentence(d.outcome)}`, `Rule ${d.rule} applied.`, 'edge', '']
    case 'research_summary': {
      const before = d.outcome_before?.outcome
      const after = d.outcome_after?.outcome
      if (d.status !== 'completed') {
        return ['search', `Research ${d.status || 'not recorded'}`, d.reason ? `${sentence(plainText(d.reason, run)).replace(/\.$/, '')}.` : 'No reason was recorded.', 'Researcher', '']
      }
      const change = before && after && before !== after ? ` ${sentence(before)} became ${after.toLowerCase()}.` : ''
      return ['search', 'Researched the gap', `${n(d.searches, 'search', 'searches')} and ${n(d.page_reads, 'page')} read, ${n(d.findings_added, 'finding')} added.${change}`, 'Researcher', '']
    }
    case 'cross_check_summary': {
      const total = (d.confirmed ?? 0) + (d.rejected ?? 0) + (d.unchecked ?? 0)
      const counts = total ? `${d.confirmed} of ${total} confirmed, ${d.rejected} rejected${d.unchecked ? `, ${d.unchecked} not checked` : ''}.` : 'No claims were sent.'
      return ['checks', d.check_status === 'Not cross-checked' ? 'Not cross-checked' : 'Claims cross-checked', counts, 'Second model', '']
    }
    case 'approved': {
      const o = d.override
      const text = o
        ? `Changed the outcome from ${sentence(o.original)} to ${sentence(o.outcome)}. Reason: ${o.reason}`
        : `Agreed with ${sentence(d.verdict)}.${d.reason ? ` Reason: ${d.reason}` : ''}`
      return ['tickCircle', 'Approved', text, who || 'Not recorded', 'person']
    }
    case 'rejected':
      return ['x', 'Rejected', d.reason ? `Reason: ${d.reason}` : 'No reason was recorded.', who || 'Not recorded', 'person']
    case 'crm_not_sent':
      return ['x', 'Finished without sending', d.reason ? `Reason: ${d.reason}` : 'Nothing was sent to Zoho CRM.', who || 'Not recorded', 'person']
    case 'crm_skipped':
      return ['x', 'Not sent to Zoho', 'Zoho sending is off on this server.', 'edge', '']
    case 'crm_push':
      return d.status === 'success'
        ? ['arrow', 'Lead created in Zoho CRM', d.lead_id ? `Lead ID ${d.lead_id}.` : 'Zoho returned no lead ID.', 'Zoho CRM', 'zoho']
        : ['errorDoc', 'Zoho didn\u2019t accept the lead', d.error ? String(d.error) : 'No reason was recorded.', 'Zoho CRM', 'zoho']
    case 'crm_login_failed':
      return ['errorDoc', 'Zoho sign-in did not finish', LOGIN_FAILED[d.reason] || 'Nothing was sent.', 'Zoho CRM', 'zoho']
    case 'visibility':
      return ['person', d.public_sample ? 'Made a public sample' : 'Made private', d.public_sample ? 'Visitors can see this run, read-only.' : 'Only people with the code can see this run.', who || 'edge', '']
    default:
      return ['doc', sentence(String(e.event || 'Event').replace(/_/g, ' ')), '', who || 'edge', '']
  }
}

function runLine(r) {
  if (r.status === 'running' || r.status === 'queued') return 'Running'
  if (r.status === 'failed') return 'Stopped with an error'
  if (r.status === 'awaiting_approval') return 'Waiting for a decision'
  if (r.status === 'approved') return 'Approved, not sent yet'
  if (r.status === 'rejected') return 'Rejected'
  if (r.crm_status === 'success') return 'Sent to Zoho CRM'
  if (r.crm_status === 'skipped') return 'Finished without sending'
  if (r.crm_status === 'off') return 'Approved, Zoho off'
  return 'Finished'
}

function Chain({ runId, filter }) {
  const { data, error, loading, reload } = useApi(`/api/runs/${encodeURIComponent(runId)}`)
  if (loading && !data) return <p className="muted">Loading the events.</p>
  if (error) return <ErrorState error={error} onRetry={reload} />
  const all = data?.audit || []
  const shown = all.filter((e) => inFilter(filter, e.source))
  const partial = all.length && !all.some((e) => e.event === 'run_started' || e.event === 'final_outcome')
  return (
    <>
      {partial ? (
        <p className="notice" role="note" style={{ marginBottom: 20 }}>
          This run was made before every step was recorded. Only the events below were logged.
        </p>
      ) : null}
      {!all.length && <StateBlock mark="notProven" title="No events were recorded" text="This run has no audit events." />}
      {all.length > 0 && !shown.length && <p className="muted">No events of this kind for this run.</p>}
      {shown.length > 0 && (
        <ol className="au-chain">
          {shown.map((e, i) => {
            const [icon, title, text, who, style] = describe(e, data)
            return (
              <li key={i} className="ev">
                <span className={`ev-i ${style}`}>
                  <Icon name={icon} size={20} />
                </span>
                <div className="ev-b">
                  <p className="ev-t wrap-any">{title}</p>
                  {text && <p className="ev-d wrap-any">{text}</p>}
                </div>
                <p className="ev-w">
                  <span className="wrap-any">{who}</span>
                  <span className="num" title={shortDate(e.created_at)}>
                    {clock(e.created_at).slice(0, 5)}
                  </span>
                </p>
              </li>
            )
          })}
        </ol>
      )}
    </>
  )
}

export default function Audit() {
  const runs = useApi('/api/runs')
  const [params, setParams] = useSearchParams()
  const [filter, setFilter] = useState('all')
  const list = useMemo(() => [...(runs.data?.runs || [])].sort((a, b) => String(b.created_at).localeCompare(String(a.created_at))), [runs.data])
  const chosen = params.get('run') || list[0]?.run_id
  const run = list.find((r) => r.run_id === chosen)

  return (
    <main id="main" className="pad au">
      <div className="au-head">
        <h1 className="dh">Who did what, and why</h1>
        {run && (
          <button type="button" className="btn btn-dark no-print" onClick={() => window.print()}>
            <Icon name="download" />
            Download as PDF
          </button>
        )}
      </div>
      {runs.data?.read_only && (
        <p className="notice no-print" role="note" style={{ marginTop: 20 }}>
          Public samples only, with names hidden. <Link to="/signin">Sign in</Link> to see every run.
        </p>
      )}
      {runs.loading && !runs.data && <p className="muted">Loading runs.</p>}
      {runs.error && <ErrorState error={runs.error} onRetry={runs.reload} />}
      {runs.data && !list.length && (
        <StateBlock
          mark="waiting"
          title="No runs yet"
          text="The audit log fills in as analyses run and people decide."
          action={
            <Link to="/new" className="btn btn-sm">
              New analysis
            </Link>
          }
        />
      )}
      {list.length > 0 && (
        <div className="au-grid">
          <nav aria-label="Runs" className="au-runs no-print">
            <ul>
              {list.map((r) => {
                const on = r.run_id === chosen
                return (
                  <li key={r.run_id}>
                    <button type="button" aria-current={on ? 'true' : undefined} className={on ? 'on' : ''} onClick={() => setParams({ run: r.run_id })}>
                      <strong className="wrap-any">{r.org_name}</strong>
                      <span className="num">{shortDate(r.created_at)}</span>
                      <span className="au-st">{runLine(r)}</span>
                    </button>
                  </li>
                )
              })}
            </ul>
          </nav>
          <section aria-label={run ? `Events for ${run.org_name}` : 'Events'}>
            {run && (
              <p className="print-only au-print-h">
                {run.org_name}, {shortDate(run.created_at)}
              </p>
            )}
            <div className="chips no-print" role="group" aria-label="Show">
              {FILTERS.map(([k, label]) => (
                <button key={k} type="button" className={`chip${filter === k ? ' on' : ''}`} aria-pressed={filter === k} onClick={() => setFilter(k)}>
                  {label}
                </button>
              ))}
            </div>
            {run ? <Chain key={run.run_id} runId={run.run_id} filter={filter} /> : <p className="muted">That run is not in the list.</p>}
          </section>
        </div>
      )}
    </main>
  )
}
