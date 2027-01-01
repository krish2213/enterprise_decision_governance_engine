import { useLayoutEffect, useRef } from 'react'
import { Link, useLocation } from 'react-router-dom'

import SidePanel from './SidePanel'
import { ErrorState } from './States'
import Status from './Status'
import { percent, plural, sentence, shortDate } from '../lib/format'
import { ACTIVE, byMonth, runStatus } from '../lib/runWords'
import { usePaged } from '../lib/usePaged'

const STEP = 20
const saveKey = (key) => `edge-panel:${key}`

function readSaved(key) {
  try {
    return JSON.parse(sessionStorage.getItem(saveKey(key)) || 'null')
  } catch {
    return null
  }
}

// The mark for an analysis in a list.
export function runMark(run) {
  if (ACTIVE.includes(run.status)) return 'running'
  if (run.status === 'failed') return 'failed'
  if (run.status === 'stopped') return 'skipped'
  return run.outcome && run.outcome !== 'Insufficient Evidence' ? 'confirmed' : 'notConfirmed'
}

function outcomeWords(run) {
  if (run.outcome) return sentence(run.outcome)
  if (run.status === 'failed') return 'No outcome: the run stopped'
  if (run.status === 'stopped') return 'No outcome: a person stopped it'
  if (ACTIVE.includes(run.status)) return 'No outcome yet'
  return run.rubric_label ? sentence(run.rubric_label) : 'No outcome recorded'
}

function Row({ run, latest, signedIn, onOpen }) {
  const before = run.research === 'changed_outcome' ? run.outcome_before_research?.outcome : null
  const strength = percent(run.evidence_strength)
  const status = runStatus(run, signedIn)
  return (
    <li>
      <Link to={`/runs/${encodeURIComponent(run.run_id)}`} className="rl-a" onClick={onOpen}>
        <span className="rl-m">
          <Status is={runMark(run)} size={26} />
        </span>
        <span className="rl-b">
          <span className="rl-d">
            <span>{shortDate(run.created_at) || 'Date not recorded'}</span>
            {latest && <span className="rl-tag">Latest</span>}
          </span>
          <span className="rl-o">{outcomeWords(run)}</span>
          {before && <span className="rl-s">Before research: {sentence(before)}</span>}
          <span className="rl-s">
            {[status, strength && `${strength} evidence strength`].filter(Boolean).join(' · ')}
          </span>
        </span>
      </Link>
    </li>
  )
}

// The panel with every run of one prospect, newest first, by month, 20 at a time. Going
// to a run and coming Back reopens it with as many runs loaded and the same scroll.
export default function RunHistory({ name, signedIn, onClose, returnFocusId }) {
  const location = useLocation()
  const saved = readSaved(location.key)
  const body = useRef(null)
  const list = usePaged(`/api/prospect-runs?name=${encodeURIComponent(name)}`, {
    first: Math.max(STEP, Math.min(100, saved?.count || 0)),
    step: STEP,
  })
  const runs = list.bodies.flatMap((b) => b.runs || [])
  const head = list.head
  const restored = useRef(false)

  useLayoutEffect(() => {
    if (restored.current || !head || !body.current) return
    restored.current = true
    if (saved?.scroll) body.current.scrollTop = saved.scroll
  }, [head, saved])

  const remember = () => {
    try {
      sessionStorage.setItem(saveKey(location.key), JSON.stringify({ count: runs.length, scroll: body.current?.scrollTop || 0 }))
    } catch {
      /* private mode: Back still reopens the panel, from the top */
    }
  }

  const total = head?.total
  return (
    <SidePanel
      open
      onClose={onClose}
      title={head?.name || name}
      subtitle={total != null ? `${total} ${plural(total, 'run')}` : null}
      returnFocusId={returnFocusId}
      bodyRef={body}
    >
      {list.loading && !head && (
        <div aria-busy="true" aria-label="Loading runs">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="skel" style={{ height: 64, marginTop: 18 }} />
          ))}
        </div>
      )}
      {list.error && <ErrorState error={list.error} onRetry={list.reload} />}
      {head && !runs.length && <p className="muted">No runs to show.</p>}
      {byMonth(runs).map(([month, rs]) => (
        <section key={month} aria-label={month}>
          <h3 className="rl-month">{month}</h3>
          <ol className="rl">
            {rs.map((r) => (
              <Row key={r.run_id} run={r} latest={r.run_id === head?.latest_run_id} signedIn={signedIn} onOpen={remember} />
            ))}
          </ol>
        </section>
      ))}
      {list.moreError && (
        <p className="error-text" role="alert">
          The next runs did not load. Try again.
        </p>
      )}
      {list.hasMore && (
        <button type="button" className="btn btn-sm" style={{ marginTop: 8 }} onClick={list.more} disabled={list.loadingMore}>
          {list.loadingMore ? 'Loading' : 'Show more'}
        </button>
      )}
    </SidePanel>
  )
}
