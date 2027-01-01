import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'

import { Icon, NotProven, Proven, Alert as AlertMark } from '../components/Icon'
import RunHistory from '../components/RunHistory'
import { ErrorState, StateBlock } from '../components/States'
import { useSession } from '../lib/backend'
import { countWord, OUTCOMES, percent, plural, sentence, shortDate } from '../lib/format'
import { reasonWords } from '../lib/plain'
import { ACTIVE } from '../lib/runWords'
import { usePaged } from '../lib/usePaged'

const PAGE = 10
const CONTROLS_MIN = 6 // fewer prospects than this: no search or filters (the server agrees)
const FILTERS = [
  ['waiting', 'Waiting for you'],
  ['decided', 'Decided'],
  ['all', 'All'],
]

// One line about the latest run, built only from stored fields: what is left open, then
// what research did. Never says research changed the outcome unless it did.
export function summaryLine(run) {
  if (ACTIVE.includes(run.status)) return 'The analysis is running.'
  if (run.status === 'failed') return 'The run stopped before an outcome was recorded.'
  if (run.status === 'stopped') return 'Stopped before it finished.'
  if (!run.outcome) {
    return run.rubric_label ? `An older run: ${run.rubric_label}.` : 'No outcome was recorded.'
  }
  const parts = []
  if (run.open_items === 0) parts.push('Nothing is left open.')
  else if (run.open_items > 0) parts.push(`${countWord(run.open_items)} open ${plural(run.open_items, 'item')} to settle.`)
  else if (run.outcome_reason) parts.push(reasonWords(run.outcome_reason, run))
  const before = run.outcome_before_research?.outcome
  const research = {
    changed_outcome: before ? `Research changed it from ${sentence(before).toLowerCase()}.` : 'Research changed the outcome.',
    found_new: 'Research found new evidence; the outcome stayed.',
    found_nothing_new: 'Research found nothing new.',
    skipped: 'Research was skipped.',
    failed: 'Research failed; the first outcome stands.',
  }[run.research]
  if (research) parts.push(research)
  return parts.join(' ')
}

// What happened after the decision, in words.
export function afterDecision(run) {
  switch (run.status) {
    case 'approved':
      return 'Approved. Waiting for the Zoho sign-in.'
    case 'rejected':
      return 'Rejected. Nothing was sent.'
    case 'completed':
      return (
        {
          success: 'Approved and sent to Zoho CRM.',
          skipped: 'Approved and finished without sending.',
          off: 'Approved. Zoho sending is off, so no lead was created.',
          failed: 'Approved. Sending to Zoho failed.',
        }[run.crm_status] || 'Approved.'
      )
    default:
      return ''
  }
}

function Board({ run }) {
  const current = run.outcome
  const before = run.research === 'changed_outcome' ? run.outcome_before_research?.outcome : null
  return (
    <div className="board" role="list" aria-label="Outcome">
      {OUTCOMES.map((o) => {
        if (o === current) {
          return (
            <div key={o} role="listitem" className="cell cur" aria-current="true">
              <span style={{ fontWeight: 600 }}>{sentence(o)}</span>
              {run.evidence_strength?.percent != null && (
                <span className="big num" aria-label={`Evidence strength ${percent(run.evidence_strength)}`}>
                  {percent(run.evidence_strength)}
                </span>
              )}
            </div>
          )
        }
        if (o === before) {
          return (
            <div key={o} role="listitem" className="cell was">
              <span>{sentence(o)}</span>
              <span className="was-note">
                <span style={{ fontSize: 15 }}>Before research</span>
                <span className="mv" aria-hidden="true">
                  <Icon name="arrow" stroke="#FF4D2E" />
                </span>
              </span>
            </div>
          )
        }
        return (
          <div key={o} role="listitem" className="cell">
            <span>{sentence(o)}</span>
          </div>
        )
      })}
    </div>
  )
}

function EarlierMark({ run }) {
  if (run.status === 'failed') return <AlertMark size={20} tone="fail" />
  if (ACTIVE.includes(run.status)) return <NotProven size={20} />
  return run.outcome && run.outcome !== 'Insufficient Evidence' ? <Proven size={20} /> : <NotProven size={20} />
}

function Prospect({ prospect, runs, signedIn, onShowAll }) {
  const [latest, ...earlier] = runs
  const id = encodeURIComponent(latest.run_id)
  const running = ACTIVE.includes(latest.status)
  const waiting = latest.status === 'awaiting_approval'
  const decided = ['approved', 'completed', 'rejected'].includes(latest.status)
  const after = afterDecision(latest)
  return (
    <section className="pros" aria-labelledby={`p-${id}`}>
      <div className="ph">
        <div style={{ minWidth: 0 }}>
          <h2 id={`p-${id}`} className="nm wrap-any">
            {latest.org_name}
          </h2>
          <p className="body" style={{ margin: '12px 0 0', fontSize: 18 }}>
            {summaryLine(latest)}
          </p>
          {after && (
            <p style={{ margin: '6px 0 0', fontWeight: 600 }}>{after}</p>
          )}
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          {running ? (
            <Link to={`/runs/${id}`} className="btn btn-dark">
              Watch it
              <Icon name="arrow" />
            </Link>
          ) : (
            <Link to={`/runs/${id}`} className="btn">
              See the proof
            </Link>
          )}
          {waiting && signedIn && (
            <Link to={`/runs/${id}/decision`} className="btn btn-dark">
              Decide
              <Icon name="arrow" />
            </Link>
          )}
          {decided && (
            <Link to={`/runs/${id}/decision`} className={`btn${latest.status === 'approved' && signedIn ? ' btn-dark' : ''}`}>
              {latest.status === 'approved' && signedIn ? 'Send to Zoho' : 'See the decision'}
            </Link>
          )}
        </div>
      </div>
      {running ? (
        <div style={{ marginTop: 28 }}>
          <StateBlock mark="running" title="Analysis in progress" text="The agents are working on it now." />
        </div>
      ) : latest.status === 'failed' ? (
        <div style={{ marginTop: 28 }}>
          <StateBlock
            mark="fail"
            title="The run stopped"
            text="No outcome was recorded. Open it to see what happened."
            action={
              <Link to={`/runs/${id}`} className="btn btn-sm">
                See what happened
              </Link>
            }
          />
        </div>
      ) : latest.status === 'stopped' ? (
        <div style={{ marginTop: 28 }}>
          <StateBlock mark="alert" title="Stopped" text="A person stopped this analysis, so it has no outcome." />
        </div>
      ) : latest.outcome ? (
        <div style={{ marginTop: 28 }}>
          <Board run={latest} />
        </div>
      ) : null}
      <ul className="earlier">
        <li>Latest run {shortDate(latest.created_at)}</li>
        {earlier.map((r) => (
          <li key={r.run_id}>
            <EarlierMark run={r} />
            <Link to={`/runs/${encodeURIComponent(r.run_id)}`} className="earlier-link">
              <span>{shortDate(r.created_at)}</span>
              <strong>
                {r.outcome
                  ? sentence(r.outcome)
                  : r.status === 'failed'
                    ? 'Failed'
                    : r.status === 'stopped'
                      ? 'Stopped'
                    : ACTIVE.includes(r.status)
                      ? 'Running'
                      : r.rubric_label || 'No outcome'}
              </strong>
              {r.evidence_strength?.percent != null && <span className="num">{percent(r.evidence_strength)}</span>}
            </Link>
          </li>
        ))}
        {prospect.run_count > runs.length && (
          <li>
            <button type="button" id={`all-${encodeURIComponent(prospect.key)}`} className="linkbtn earlier-all" onClick={() => onShowAll(prospect)}>
              Show all {prospect.run_count} runs
            </button>
          </li>
        )}
      </ul>
    </section>
  )
}

// The prospects of every loaded page, in order, each with its shown runs (latest first).
export function prospectsOf(bodies) {
  const byId = new Map()
  for (const b of bodies) for (const r of b.runs || []) byId.set(r.run_id, r)
  const out = []
  for (const b of bodies) {
    for (const p of b.prospects || []) {
      const runs = (p.run_ids || []).map((id) => byId.get(id)).filter(Boolean)
      if (runs.length) out.push({ prospect: p, runs })
    }
  }
  return out
}

function Controls({ text, onText, filter, counts, onFilter }) {
  return (
    <div className="rc">
      <div className="rc-q">
        <label className="label" htmlFor="rq">
          Search by company name
        </label>
        <input id="rq" className="field" type="search" autoComplete="off" value={text} onChange={(e) => onText(e.target.value)} />
      </div>
      <div className="chips" role="group" aria-label="Show">
        {FILTERS.map(([k, label]) => (
          <button key={k} type="button" className={`chip${filter === k ? ' on' : ''}`} aria-pressed={filter === k} onClick={() => onFilter(k)}>
            {label} <span className="num">{counts?.[k] ?? 0}</span>
          </button>
        ))}
      </div>
    </div>
  )
}

export default function Runs() {
  const { signedIn } = useSession()
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const location = useLocation()
  const q = params.get('q') || ''
  const chosen = params.get('show') || ''
  const panel = params.get('panel')
  const shown = Math.max(PAGE, Math.min(100, Number(params.get('n')) || PAGE))
  const list = usePaged(`/api/runs?filter=${chosen || 'default'}${q ? `&q=${encodeURIComponent(q)}` : ''}`, { first: shown, step: PAGE })
  const head = list.head
  const items = prospectsOf(list.bodies)
  const readOnly = head?.read_only
  const badZohoLink = params.get('crm') === 'invalid_state'
  const controls = (head?.overall?.all ?? 0) >= CONTROLS_MIN
  const waiting = head?.overall?.waiting ?? 0

  // The search box follows the address (Back), and the address follows the box after a
  // short pause, without adding a history entry per key.
  const [text, setText] = useState(q)
  useEffect(() => setText(q), [q])
  useEffect(() => {
    if (text.trim() === q) return undefined
    const t = setTimeout(() => update({ q: text.trim() || null, n: null }), 300)
    return () => clearTimeout(t)
  }, [text])

  function update(changes, { push = false, state } = {}) {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) {
      if (v == null || v === '') next.delete(k)
      else next.set(k, String(v))
    }
    setParams(next, { replace: !push, state })
  }

  const loaded = items.filter((i) => !i.prospect.pinned).length
  async function showMore() {
    await list.more()
  }
  useEffect(() => {
    if (loaded > PAGE && loaded !== shown) update({ n: loaded })
  }, [loaded])

  const openPanel = (p) => update({ panel: p.name }, { push: true, state: { panel: true } })
  const closePanel = () => {
    if (location.state?.panel) navigate(-1)
    else update({ panel: null })
  }
  const panelKey = panel ? panel.trim().toLowerCase() : ''

  let heading = 'Runs'
  if (head && !readOnly) {
    heading =
      waiting > 0
        ? `${countWord(waiting)} ${plural(waiting, 'prospect is', 'prospects are')} waiting for your decision`
        : 'No prospect is waiting for your decision'
  }
  if (head && readOnly) heading = 'Sample runs'
  const filter = head?.filter || chosen || 'all'
  const empty = head && !items.length

  return (
    <main id="main" className="pad page">
      <div className="runs-head">
        <h1 style={{ fontSize: 26, letterSpacing: '-0.02em', fontWeight: 600 }}>{heading}</h1>
        {signedIn && (
          <Link to="/new" className="btn btn-orange">
            <Icon name="plus" />
            New analysis
          </Link>
        )}
      </div>
      {badZohoLink && (
        <p className="notice" role="status" style={{ marginBottom: 24 }}>
          <AlertMark size={24} />
          <span>That Zoho sign-in link was not valid or was already used. Nothing was sent. Open the run to connect again.</span>
        </p>
      )}
      {readOnly && (
        <p className="notice" style={{ marginBottom: 24 }}>
          <AlertMark size={24} />
          <span>
            You are viewing runs the owner made public, read-only. <Link to="/signin">Sign in</Link> to start
            analyses and make decisions.
          </span>
        </p>
      )}
      {controls && (
        <Controls text={text} onText={setText} filter={filter} counts={head?.counts} onFilter={(k) => update({ show: k, n: null })} />
      )}
      {list.loading && !head && (
        <div aria-busy="true" aria-label="Loading runs">
          {[0, 1].map((i) => (
            <section key={i} className="pros">
              <div className="skel" style={{ width: '40%', height: 56 }} />
              <div className="skel" style={{ width: '60%', height: 20, marginTop: 14 }} />
              <div className="board" style={{ marginTop: 28 }}>
                {OUTCOMES.map((o) => (
                  <div key={o} className="cell skel-cell" />
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
      {list.error && <ErrorState error={list.error} onRetry={list.reload} />}
      {empty && (head.overall?.all ?? 0) === 0 && (
        <StateBlock
          mark="waiting"
          title={readOnly ? 'No sample runs yet' : 'No runs yet'}
          text={readOnly ? 'The owner has not made any run public.' : 'Start an analysis to see a prospect here.'}
          action={
            signedIn ? (
              <Link to="/new" className="btn btn-sm btn-orange">
                <Icon name="plus" />
                New analysis
              </Link>
            ) : null
          }
        />
      )}
      {empty && (head.overall?.all ?? 0) > 0 && (
        <StateBlock
          mark="notProven"
          title="No prospect matches"
          text={q ? `No company name contains \u201c${q}\u201d here.` : 'No prospect is in this group.'}
          action={
            <button type="button" className="btn btn-sm" onClick={() => update({ q: null, show: 'all', n: null })}>
              Show all prospects
            </button>
          }
        />
      )}
      {items.map(({ prospect, runs }) => (
        <Prospect key={prospect.key} prospect={prospect} runs={runs} signedIn={signedIn} onShowAll={openPanel} />
      ))}
      {list.moreError && (
        <p className="error-text" role="alert">
          The next prospects did not load. Try again.
        </p>
      )}
      {list.hasMore && (
        <button type="button" className="btn" style={{ marginTop: 8 }} onClick={showMore} disabled={list.loadingMore}>
          {list.loadingMore ? 'Loading' : 'Show more prospects'}
        </button>
      )}
      {items.length > 0 && (
        <p className="muted" style={{ marginTop: 24, fontSize: 15 }}>
          Percentages are evidence strength: the share of claims a second model confirmed. They are not a chance of
          winning.
        </p>
      )}
      {panel && (
        <RunHistory key={panelKey} name={panel} signedIn={signedIn} onClose={closePanel} returnFocusId={`all-${encodeURIComponent(panelKey)}`} />
      )}
    </main>
  )
}
