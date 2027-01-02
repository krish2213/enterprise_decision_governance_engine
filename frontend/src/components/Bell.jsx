import { Bell as BellIcon, ChevronRight, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'

import { api } from '../lib/api'
import { useBackend } from '../lib/backend'
import { sentence, shortDate } from '../lib/format'
import { useMenu } from './Menu'
import { Late } from './Wait'

const DECIDED = 'edge-decided'
// Called right after a decision, so the number is right at once.
export const decisionMade = () => window.dispatchEvent(new Event(DECIDED))

// The prospects waiting for a decision: read on each page change, when the tab is shown
// again and right after a decision. No timer. The last answer stays until the next one.
function useWaiting() {
  const { ready } = useBackend()
  const { pathname } = useLocation()
  const [state, setState] = useState({ rows: [], count: null, failed: false })
  const current = useRef(null)
  const load = useCallback(async () => {
    current.current?.abort()
    const ctrl = new AbortController()
    current.current = ctrl
    setState((s) => (s.failed ? { ...s, failed: false } : s))
    try {
      const d = await api('/api/runs?filter=waiting&limit=100', { signal: ctrl.signal })
      if (d.read_only) throw new Error('the code is not accepted any more')
      const runs = new Map(d.runs.map((r) => [r.run_id, r]))
      const rows = d.prospects.filter((p) => !p.pinned).map((p) => runs.get(p.latest_run_id))
      if (!ctrl.signal.aborted) setState({ rows: rows.filter(Boolean), count: d.counts.waiting, failed: false })
    } catch {
      if (!ctrl.signal.aborted) setState({ rows: [], count: null, failed: true }) // the bell shows no number
    }
  }, [])
  useEffect(() => {
    if (ready) load()
  }, [ready, pathname, load])
  useEffect(() => {
    const shown = () => {
      if (ready && document.visibilityState === 'visible') load()
    }
    document.addEventListener('visibilitychange', shown)
    window.addEventListener(DECIDED, load)
    return () => {
      document.removeEventListener('visibilitychange', shown)
      window.removeEventListener(DECIDED, load)
    }
  }, [ready, load])
  useEffect(() => () => current.current?.abort(), [])
  return { ...state, load }
}

// Two waiting prospects with one name are told apart by the company selling to them.
const nameKey = (r) => r.org_name.trim().replace(/\s+/g, ' ').toLowerCase()
function bellName(row, rows) {
  const twin = rows.some((r) => r !== row && nameKey(r) === nameKey(row))
  return twin && row.principal_name ? `${row.org_name} for ${row.principal_name}` : row.org_name
}

export default function Bell() {
  const { rows, count, failed, load } = useWaiting()
  const { open, box, button, toggle, close, shut } = useMenu()
  const label = count > 0 ? `Notifications, ${count} waiting` : 'Notifications'
  return (
    <div className="bell" ref={box}>
      <button ref={button} type="button" className="bell-b" aria-label={label} title="Notifications" aria-expanded={open} aria-controls="bell-panel" onClick={toggle}>
        <BellIcon size={21} />
        {count > 0 && (
          <span className="bell-n" aria-hidden="true">
            {count}
          </span>
        )}
      </button>
      {open && (
        <div className="bp" id="bell-panel" role="region" aria-label="Waiting for you">
          <div className="bp-h">
            <p>Waiting for you</p>
            <button type="button" className="rm" aria-label="Close" onClick={shut}>
              <X size={20} />
            </button>
          </div>
          {count == null && !failed ? (
            <p className="bp-none">
              <Late on label="Loading what is waiting for you" />
            </p>
          ) : failed ? (
            <p className="bp-none">
              This couldn&rsquo;t load.{' '}
              <button type="button" className="linkbtn" onClick={load}>
                Try again
              </button>
            </p>
          ) : !rows.length ? (
            <p className="bp-none">Nothing is waiting for you.</p>
          ) : (
            <ul className="bp-list">
              {rows.map((r) => (
                <li key={r.run_id}>
                  <Link className="bi" to={`/runs/${encodeURIComponent(r.run_id)}/decision`} onClick={close}>
                    <span className="bi-t">
                      <strong className="wrap-any">Decide on {bellName(r, rows)}</strong>
                      <span>{[r.outcome ? sentence(r.outcome) : 'No outcome recorded', shortDate(r.created_at)].filter(Boolean).join(', ')}</span>
                    </span>
                    <ChevronRight size={18} />
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  )
}
