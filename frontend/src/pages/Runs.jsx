import { Link, useSearchParams } from 'react-router-dom'

import { Icon, NotProven, Proven, Alert as AlertMark } from '../components/Icon'
import { ErrorState, StateBlock } from '../components/States'
import { useSession } from '../lib/backend'
import { countWord, OUTCOMES, percent, plural, sentence, shortDate } from '../lib/format'
import { reasonWords } from '../lib/plain'
import { useApi } from '../lib/useApi'

const ACTIVE = ['queued', 'running']

// One line about the latest run, built only from stored fields: what is left open, then
// what research did. Never says research changed the outcome unless it did.
export function summaryLine(run) {
  if (ACTIVE.includes(run.status)) return 'The analysis is running.'
  if (run.status === 'failed') return 'The run stopped before an outcome was recorded.'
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

function Prospect({ runs, signedIn }) {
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
                    : ACTIVE.includes(r.status)
                      ? 'Running'
                      : r.rubric_label || 'No outcome'}
              </strong>
              {r.evidence_strength?.percent != null && <span className="num">{percent(r.evidence_strength)}</span>}
            </Link>
          </li>
        ))}
      </ul>
    </section>
  )
}

// Group by prospect (the latest run decides the order), newest first.
export function groupRuns(runs) {
  const groups = new Map()
  for (const r of runs || []) {
    const key = String(r.org_name || '').trim().toLowerCase()
    if (!groups.has(key)) groups.set(key, [])
    groups.get(key).push(r)
  }
  const out = [...groups.values()].map((g) => g.sort((a, b) => String(b.created_at).localeCompare(String(a.created_at))))
  return out.sort((a, b) => String(b[0].created_at).localeCompare(String(a[0].created_at)))
}

export default function Runs() {
  const { signedIn } = useSession()
  const { data, error, loading, reload } = useApi('/api/runs')
  const groups = groupRuns(data?.runs)
  const waiting = groups.filter((g) => g[0].status === 'awaiting_approval').length
  const readOnly = data?.read_only
  const [params] = useSearchParams()
  const badZohoLink = params.get('crm') === 'invalid_state'

  let heading = 'Runs'
  if (data && !readOnly) {
    heading =
      waiting > 0
        ? `${countWord(waiting)} ${plural(waiting, 'prospect is', 'prospects are')} waiting for your decision`
        : 'No prospect is waiting for your decision'
  }
  if (data && readOnly) heading = 'Sample runs'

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
      {loading && !data && (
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
      {error && <ErrorState error={error} onRetry={reload} />}
      {data && groups.length === 0 && (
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
      {groups.map((g) => (
        <Prospect key={g[0].run_id} runs={g} signedIn={signedIn} />
      ))}
      {data && groups.length > 0 && (
        <p className="muted" style={{ marginTop: 24, fontSize: 15 }}>
          Percentages are evidence strength: the share of claims a second model confirmed. They are not a chance of
          winning.
        </p>
      )}
    </main>
  )
}
