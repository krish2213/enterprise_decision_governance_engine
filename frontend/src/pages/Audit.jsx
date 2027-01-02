import { ArrowRight, Check, CheckCheck, CircleStop, Download, FileText, Flag, Play, Search, TriangleExclamationPoint, UserRound, X } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import Edge from '../components/Edge'
import Loading from '../components/Loading'
import PageFailure from '../components/PageFailure'
import SidePanel from '../components/SidePanel'
import { ErrorState, StateBlock } from '../components/States'
import { BusyButton, Late, Turning } from '../components/Wait'
import { clock, plural, sentence, shortDate } from '../lib/format'
import { capital, checkWords, plainText } from '../lib/plain'
import { useApi } from '../lib/useApi'
import { useMedia } from '../lib/useMedia'
import { usePaged } from '../lib/usePaged'
import { useSearchBox } from '../lib/useSearchBox'
import { useLate } from '../lib/waits'

const PAGE = 20
const PANEL_FROM = 5 // on phones, a list this long opens in the side panel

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
  other_region: 'The Zoho account was from another region. Nothing was sent.',
  expired: 'The Zoho sign-in ran out. Nothing was sent.',
  no_access: 'Zoho did not accept the sign-in. Nothing was sent.',
  india_only: 'The Zoho account was not in the India data centre. Nothing was sent.',
  not_configured: 'Zoho is not set up on the server. Nothing was sent.',
  missing_code: 'Zoho returned no sign-in code. Nothing was sent.',
}

// [Icon, title, text, who, style] for one stored event. style: 'person' (orange disc),
// 'zoho' (ink disc) or '' (outlined).
export function describe(e, run) {
  const d = e.detail || {}
  const who = e.actor || ''
  switch (e.event) {
    case 'run_started': {
      const seller = (d.seller_documents || []).length
      const client = (d.client_documents || []).length
      const docs = `${seller ? `With ${n(seller, 'company document')}` : 'With no company documents'}. ${client ? `${n(client, 'prospect document')}.` : 'No prospect documents.'}`
      return [Play, 'Run started', docs, who || 'Not recorded', 'person']
    }
    case 'first_outcome':
      return [Flag, `First outcome: ${sentence(d.outcome)}`, `Rule ${d.rule} applied.${d.check_status ? ` ${checkWords(d.check_status)}.` : ''}`, <Edge />, '']
    case 'final_outcome':
      return [Flag, `Final outcome: ${sentence(d.outcome)}`, `Rule ${d.rule} applied.`, <Edge />, '']
    case 'research_summary': {
      const before = d.outcome_before?.outcome
      const after = d.outcome_after?.outcome
      if (d.status !== 'completed') {
        return [Search, `Research ${d.status || 'not recorded'}`, d.reason ? `${capital(plainText(d.reason, run)).replace(/\.$/, '')}.` : 'No reason was recorded.', 'Researcher', '']
      }
      const change = before && after && before !== after ? ` ${sentence(before)} became ${after.toLowerCase()}.` : ''
      return [Search, 'Researched the gap', `${n(d.searches, 'search', 'searches')} and ${n(d.page_reads, 'page')} read, ${n(d.findings_added, 'finding')} added.${change}`, 'Researcher', '']
    }
    case 'cross_check_summary': {
      const total = (d.confirmed ?? 0) + (d.rejected ?? 0) + (d.unchecked ?? 0)
      const counts = total ? `${d.confirmed} of ${total} confirmed, ${d.rejected} rejected${d.unchecked ? `, ${d.unchecked} not checked` : ''}.` : 'No claims were sent.'
      return [CheckCheck, d.check_status === 'Not cross-checked' ? 'Claims not checked' : 'Claims checked', counts, 'Quality Assurance', '']
    }
    case 'stopped':
      return [CircleStop, 'Stopped', 'The analysis was stopped before it finished.', who || 'Not recorded', 'person']
    case 'approved': {
      const o = d.override
      const text = o
        ? `Changed the outcome from ${sentence(o.original)} to ${sentence(o.outcome)}. Reason: ${o.reason}`
        : `Agreed with ${sentence(d.verdict)}.${d.reason ? ` Reason: ${d.reason}` : ''}`
      return [Check, 'Approved', text, who || 'Not recorded', 'person']
    }
    case 'rejected':
      return [X, 'Rejected', d.reason ? `Reason: ${d.reason}` : 'No reason was recorded.', who || 'Not recorded', 'person']
    case 'crm_not_sent':
      return [X, 'Finished without syncing', d.reason ? `Reason: ${d.reason}` : 'Nothing was sent to Zoho CRM.', who || 'Not recorded', 'person']
    case 'crm_skipped':
      return [X, 'Not synced to Zoho', d.reason === 'outcome_not_synced' ? 'This outcome isn\u2019t synced to Zoho CRM.' : 'Zoho sync is off on this server.', <Edge />, '']
    case 'crm_push':
      return d.status === 'success'
        ? [ArrowRight, d.action === 'updated' ? 'Lead updated in Zoho CRM' : 'Lead created in Zoho CRM', d.lead_id ? `Lead ID ${d.lead_id}.` : 'Zoho returned no lead ID.', 'Zoho CRM', 'zoho']
        : [TriangleExclamationPoint, 'Zoho didn\u2019t accept the lead', 'Nothing was created.', 'Zoho CRM', 'zoho']
    case 'crm_sync_started':
      return [ArrowRight, 'Signed in to Zoho', 'The sync started.', 'Zoho CRM', 'zoho']
    case 'crm_report':
      return d.status === 'attached'
        ? [FileText, 'Final report attached', d.token_revoked ? 'Zoho access was ended.' : 'Zoho access could not be ended; it runs out within an hour.', 'Zoho CRM', 'zoho']
        : [TriangleExclamationPoint, 'The final report wasn\u2019t attached', 'The lead is safe.', 'Zoho CRM', 'zoho']
    case 'crm_report_skipped':
      return [X, 'Finished without the report', 'The lead stays in Zoho without it.', who || 'Not recorded', 'person']
    case 'crm_login_failed':
      return [TriangleExclamationPoint, 'Zoho sign-in did not finish', LOGIN_FAILED[d.reason] || 'Nothing was sent.', 'Zoho CRM', 'zoho']
    case 'visibility':
      return [UserRound, d.public_sample ? 'Made a public sample' : 'Made private', d.public_sample ? 'Visitors can see this run, read-only.' : 'Only people with the code can see this run.', who || <Edge />, '']
    default:
      return [FileText, sentence(String(e.event || 'Event').replace(/_/g, ' ')), '', who || <Edge />, '']
  }
}

function runLine(r) {
  if (r.status === 'running' || r.status === 'queued') return 'Running'
  if (r.status === 'failed') return 'Stopped with an error'
  if (r.status === 'stopped') return 'Stopped'
  if (r.status === 'awaiting_approval') return 'Waiting for a decision'
  if (r.status === 'approved') return 'Approved, not synced yet'
  if (r.status === 'rejected') return 'Rejected'
  if (r.crm_status === 'success') return 'Synced to Zoho CRM'
  if (r.crm_status === 'skipped') return 'Finished without syncing'
  if (r.crm_status === 'off') return 'Approved, Zoho sync off'
  if (r.crm_status === 'not_proceeded') return 'Decided, not synced'
  return 'Finished'
}

// The events of the run before stay for a moment, so a quick answer changes them at once.
function Chain({ run, chosen, filter }) {
  const { data, error, reload } = run
  const other = data?.run_id !== chosen
  const late = useLate(other && !error)
  if (error) return <ErrorState error={error} onRetry={reload} />
  if (!data || (other && late)) return <Turning on={late} label="Loading the events" />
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
      {!all.length && <StateBlock mark="notConfirmed" title="No events were recorded" text="This run has no audit events." />}
      {all.length > 0 && !shown.length && <p className="muted">No events of this kind for this run.</p>}
      {shown.length > 0 && (
        <ol className="au-chain">
          {shown.map((e, i) => {
            const [EventIcon, title, text, who, style] = describe(e, data)
            return (
              <li key={i} className="ev">
                <span className={`ev-i ${style}`}>
                  <EventIcon size={20} />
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

// Search, the runs (newest first) and "Show more": in the side column, or in the panel.
function RunPicker({ text, onText, list, chosen, onChoose }) {
  const runs = list.bodies.flatMap((b) => b.runs || [])
  return (
    <>
      <div className="au-q">
        <label className="label" htmlFor="aq">
          Search by company name
        </label>
        <div className="q-in">
          <input id="aq" className="field" type="search" autoComplete="off" value={text} onChange={(e) => onText(e.target.value)} />
          <Late on={list.loading} label="Searching" />
        </div>
      </div>
      {list.error && <ErrorState error={list.error} onRetry={list.reload} />}
      {!runs.length && <p className="muted">No company name contains that.</p>}
      <ul>
        {runs.map((r) => {
          const on = r.run_id === chosen
          return (
            <li key={r.run_id}>
              <button type="button" aria-current={on ? 'true' : undefined} className={on ? 'on' : ''} onClick={() => onChoose(r.run_id)}>
                <strong className="wrap-any">{r.org_name}</strong>
                <span>{shortDate(r.created_at)}</span>
                <span className="au-st">{runLine(r)}</span>
              </button>
            </li>
          )
        })}
      </ul>
      {list.moreError && (
        <p className="error-text" role="alert">
          The next runs did not load. Try again.
        </p>
      )}
      {list.hasMore && (
        <BusyButton small className="btn btn-sm au-more" onClick={list.more} busy={list.loadingMore} disabled={list.loading}>
          Show more
        </BusyButton>
      )}
    </>
  )
}

export default function Audit() {
  const [params, setParams] = useSearchParams()
  const q = params.get('q') || ''
  const list = usePaged(`/api/runs?by=run${q ? `&q=${encodeURIComponent(q)}` : ''}`, { first: PAGE, step: PAGE })
  // The newest run, until the person chooses one; a search never changes the events on show.
  const [first, setFirst] = useState(null)
  const newest = list.head?.runs?.[0]?.run_id
  if (!first && newest) setFirst(newest)
  const chosen = params.get('run') || first
  const chosenRun = useApi(chosen ? `/api/runs/${encodeURIComponent(chosen)}` : null, { skip: !chosen })
  const run = chosenRun.data?.run_id === chosen ? chosenRun.data : null
  const [filter, setFilter] = useState('all')
  const phone = useMedia('(max-width: 900px)')
  const [picking, setPicking] = useState(false)
  const total = list.head?.total ?? 0
  const inPanel = phone && (total >= PANEL_FROM || list.hasMore)
  const readOnly = list.head?.read_only
  const none = list.head && (list.head.total_runs ?? 0) === 0

  const [text, setText] = useSearchBox(q, (words) => {
    const next = new URLSearchParams(params)
    if (words) next.set('q', words)
    else next.delete('q')
    setParams(next, { replace: true })
  })

  const choose = (id) => {
    const next = new URLSearchParams(params)
    next.set('run', id)
    setParams(next)
    setPicking(false)
  }
  const picker = <RunPicker text={text} onText={setText} list={list} chosen={chosen} onChoose={choose} />

  if (!list.head) {
    return <main id="main">{list.error ? <PageFailure error={list.error} onRetry={list.reload} /> : <Loading process="audit" />}</main>
  }
  // The first run's events belong to the same wait.
  if (chosen && !chosenRun.data && !chosenRun.error) {
    return (
      <main id="main">
        <Loading process="audit" />
      </main>
    )
  }
  return (
    <main id="main" className="pad au">
      <div className="au-head">
        <h1 className="dh">Who did what, and why</h1>
        {run && (
          <button type="button" className="btn btn-dark no-print" onClick={() => window.print()}>
            <Download size={20} />
            Download as PDF
          </button>
        )}
      </div>
      {readOnly && (
        <p className="notice no-print" role="note" style={{ marginTop: 20 }}>
          Public samples only, with names hidden. <Link to="/signin">Sign in</Link> to see every run.
        </p>
      )}
      {none && (
        <div style={{ marginTop: 32 }}>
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
        </div>
      )}
      {!none && (
        <div className="au-grid">
          {inPanel ? (
            <div className="au-pick no-print">
              <button type="button" id="au-pick" className="btn" onClick={() => setPicking(true)}>
                Choose a run
              </button>
              <span className="muted">
                {total} {plural(total, 'run')}
              </span>
            </div>
          ) : (
            <nav aria-label="Runs" className="au-runs no-print">
              {picker}
            </nav>
          )}
          <section aria-label={run ? `Events for ${run.org_name}` : 'Events'}>
            {run && (
              <p className={`au-run-h${inPanel ? '' : ' print-only'}`}>
                <strong className="wrap-any">{run.org_name}</strong>
                {shortDate(run.started_at || run.created_at) && <span>, {shortDate(run.started_at || run.created_at)}</span>}
              </p>
            )}
            <div className="chips no-print" role="group" aria-label="Show">
              {FILTERS.map(([k, label]) => (
                <button key={k} type="button" className={`chip${filter === k ? ' on' : ''}`} aria-pressed={filter === k} onClick={() => setFilter(k)}>
                  {label}
                </button>
              ))}
            </div>
            {chosen ? <Chain run={chosenRun} chosen={chosen} filter={filter} /> : <p className="muted">Choose a run to see its events.</p>}
          </section>
        </div>
      )}
      {inPanel && picking && (
        <SidePanel open onClose={() => setPicking(false)} title="Runs" subtitle={`${total} ${plural(total, 'run')}`} returnFocusId="au-pick">
          <nav aria-label="Runs" className="au-runs">
            {picker}
          </nav>
        </SidePanel>
      )}
    </main>
  )
}
