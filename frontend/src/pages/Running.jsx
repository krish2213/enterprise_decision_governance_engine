import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { Icon } from '../components/Icon'
import { ErrorState } from '../components/States'
import { api } from '../lib/api'
import { AGENT_ICONS, AGENT_NAMES, NODES, eventWords, stageHeading } from '../lib/agents'
import { clock, minutesSeconds } from '../lib/format'
import { usePoll } from '../lib/useApi'

// Run in progress (design: Running.dc.html). Polls /progress every 4 s while the run is
// live, pauses while the tab is hidden and stops at the end. A refresh picks up the same
// run from its id in the address. No duration is promised.

const POLL_MS = 4000

// Graph geometry from the design (1232 x 300).
const POS = {
  company_analyst: [26, 36, -15, 114],
  client_collector: [26, 196, -15, 274],
  client_synthesizer: [216, 196, 175, 274],
  scorer: [406, 116, 365, 194],
  advocate: [596, 36, 555, 114],
  skeptic: [596, 196, 555, 274],
  cross_check: [786, 116, 745, 194],
  researcher: [966, 196, 925, 274],
  reporter: [966, 36, 925, 114],
  outreach_strategist: [1138, 36, 1097, 114],
}
const EDGES = [
  ['company_analyst', 'scorer', 'M60 70 H346 L383 150 H440'],
  ['client_collector', 'client_synthesizer', 'M60 230 H250'],
  ['client_synthesizer', 'scorer', 'M250 230 H346 L383 150 H440'],
  ['scorer', 'advocate', 'M440 150 H516 L553 70 H630'],
  ['scorer', 'skeptic', 'M440 150 H516 L553 230 H630'],
  ['advocate', 'cross_check', 'M630 70 H706 L743 150 H820'],
  ['skeptic', 'cross_check', 'M630 230 H706 L743 150 H820'],
  ['cross_check', 'researcher', 'M820 150 H878 L915 230 H1000'],
  ['researcher', 'cross_check', 'M1000 244 H903 L866 164 H820'],
  ['cross_check', 'reporter', 'M820 150 H878 L915 70 H1000'],
  ['reporter', 'outreach_strategist', 'M1000 70 H1172'],
]

function nodeState(stage) {
  const s = stage?.status
  return {
    run: s === 'running',
    fin: s === 'done',
    failed: s === 'failed',
    skipped: s === 'skipped' || s === 'not_run' || s === 'stopped',
  }
}

function Orb({ inset = -13, size = 94, width = 6, both = true }) {
  return (
    <svg viewBox="0 0 100 100" aria-hidden="true" className="orb" style={{ position: 'absolute', inset, width: size, height: size }}>
      <path d="M50 4 A46 46 0 0 1 96 50" fill="none" stroke="#FF4D2E" strokeWidth={width} strokeLinecap="round" />
      {both && <path d="M50 96 A46 46 0 0 1 4 50" fill="none" stroke="#14121F" strokeWidth={width} strokeLinecap="round" />}
    </svg>
  )
}

function DoneTick() {
  return (
    <span className="tk node-tick">
      <svg viewBox="0 0 24 24" aria-hidden="true" width="24" height="24">
        <circle cx="12" cy="12" r="11" fill="#FF4D2E" />
        <path d="M7 12.4l3.4 3.4L17 9" fill="none" stroke="#14121F" strokeWidth="2.4" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </span>
  )
}

function Graph({ stages }) {
  const by = Object.fromEntries((stages || []).map((s) => [s.key, s]))
  const st = Object.fromEntries(NODES.map((n) => [n.key, nodeState(by[n.stage])]))
  const describe = NODES.map((n) => {
    const s = st[n.key]
    const word = s.run ? 'running' : s.fin ? 'finished' : s.failed ? 'failed' : s.skipped ? 'skipped' : 'waiting'
    return `${n.name}: ${word}`
  }).join('; ')
  return (
    <div className="gwrap">
      <div className="graph" role="img" aria-label={`Agents and how work passes between them. ${describe}.`}>
        <svg viewBox="0 0 1232 300" aria-hidden="true" className="graph-lines">
          {EDGES.map(([a, b, d]) => {
            const on = st[b].run && (st[a].fin || st[a].run) && !(a === 'researcher')
            const was = st[a].fin && (st[b].fin || st[b].run || a === 'researcher')
            return (
              <path
                key={d}
                d={d}
                fill="none"
                stroke={on ? '#FF4D2E' : was ? '#14121F' : '#D3D7E2'}
                strokeWidth={on ? 4 : 2.5}
                strokeLinejoin="round"
                style={{ transition: 'stroke .4s' }}
              />
            )
          })}
        </svg>
        {EDGES.map(([a, b, d]) =>
          st[b].run && (st[a].fin || st[a].run) && a !== 'researcher' ? (
            <span key={`pk${d}`} className="pk" aria-hidden="true" style={{ offsetPath: `path('${d}')` }} />
          ) : null,
        )}
        {NODES.map((n) => {
          const s = st[n.key]
          const [x, y, lx, ly] = POS[n.key]
          const cls = s.run ? 'node run' : s.fin ? 'node fin' : s.failed ? 'node failed' : 'node'
          return (
            <div key={n.key}>
              <div className={cls} style={{ left: x, top: y }}>
                <span className="node-c">
                  <Icon name={n.icon} size={28} />
                </span>
                {s.run && <Orb />}
                {s.fin && <DoneTick />}
              </div>
              <p className={`node-l${s.run ? ' run' : s.fin ? ' fin' : ''}`} style={{ left: lx, top: ly }}>
                <span>
                  {n.name}
                  {s.failed && ' (failed)'}
                  {by[n.stage]?.status === 'skipped' && ' (skipped)'}
                </span>
              </p>
            </div>
          )
        })}
      </div>
    </div>
  )
}

// Newest first; an identical outcome line is shown once.
function feedOf(events, startedAt, run) {
  const seen = new Set()
  const out = []
  for (const e of events || []) {
    const w = eventWords(e, run)
    if (!w.text) continue
    const key = `${e.kind}|${w.text}`
    if (e.kind === 'milestone' && seen.has(key)) continue
    seen.add(key)
    const secs = e.at && startedAt ? (new Date(e.at) - new Date(startedAt)) / 1000 : null
    out.push({ ...w, key: `${e.at}|${out.length}`, at: secs })
  }
  return out.reverse().slice(0, 8)
}

function Feed({ items }) {
  if (!items.length) {
    return <p className="muted">Nothing has happened yet. Events appear here as the agents work.</p>
  }
  return (
    <ol className="feed">
      {items.map((f, i) => (
        <li key={f.key} className={`enter${i === 0 ? ' first' : ''}${f.tone ? ` ${f.tone}` : ''}`}>
          <span className="feed-i">
            <Icon name={f.icon} size={20} />
          </span>
          <span className="wrap-any">
            {f.tone === 'fail' && <span className="sr-only">Problem: </span>}
            {f.text}
          </span>
          <span className="feed-t num">{f.at != null && f.at >= 0 ? minutesSeconds(f.at) : ''}</span>
        </li>
      ))}
    </ol>
  )
}

function Started({ times, crossCheck }) {
  const list = [...(times || [])]
  if (crossCheck?.started_at) {
    const at = list.findIndex((t) => t.stage === 'research')
    const row = { agent: 'cross_check', started_at: crossCheck.started_at, status: crossCheck.status }
    list.splice(at < 0 ? list.length : at, 0, row)
  }
  const rows = list.filter((t) => t.started_at)
  if (!rows.length) return <p className="muted">No agent has started yet.</p>
  return (
    <ol className="started">
      {rows.map((a, i) => {
        const run = a.status === 'running'
        return (
          <li key={a.agent} className="enter">
            {i < rows.length - 1 && <span className="started-line" aria-hidden="true" />}
            <span className={`started-i${run ? ' run' : ''}`}>
              {run && <Orb inset={-5} size={44} width={9} both={false} />}
              <Icon name={AGENT_ICONS[a.agent] || 'doc'} size={18} />
            </span>
            <span style={{ fontWeight: run ? 700 : 500 }}>
              {AGENT_NAMES[a.agent] || a.agent}
              {run && <span className="sr-only"> (running)</span>}
            </span>
            <span className="num started-t">{clock(a.started_at)}</span>
          </li>
        )
      })}
    </ol>
  )
}

function useTicking(base, active) {
  const [now, setNow] = useState(() => Date.now())
  const at = useRef(Date.now())
  useEffect(() => {
    at.current = Date.now()
  }, [base])
  useEffect(() => {
    if (!active) return undefined
    const t = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(t)
  }, [active])
  if (base == null) return null
  return active ? base + Math.max(0, (now - at.current) / 1000) : base
}

export default function Running({ runId, run, onFinished }) {
  const [p, setP] = useState(null)
  const [error, setError] = useState(null)
  const load = useCallback(async () => {
    try {
      const data = await api(`/api/runs/${encodeURIComponent(runId)}/progress`)
      setP(data)
      setError(null)
    } catch (e) {
      setError(e)
    }
  }, [runId])
  useEffect(() => {
    load()
  }, [load])
  const live = !p || p.running
  usePoll(load, POLL_MS, live && !error?.kind?.startsWith('not_found'))

  const stages = p?.stages || []
  const total = stages.length || 9
  const finished = stages.filter((s) => ['done', 'skipped', 'not_run', 'failed', 'stopped'].includes(s.status)).length
  const current = stages.findIndex((s) => s.status === 'running')
  const failed = p?.status === 'failed'
  const done = p && !p.running
  const elapsed = useTicking(p?.elapsed_seconds ?? null, !!p?.running)
  const org = run?.org_name
  const principal = run?.principal_name

  let heading
  let sub
  if (!p) {
    heading = 'Getting ready'
    sub = ''
  } else if (failed) {
    const bad = stages.find((s) => s.status === 'failed')
    heading = 'The analysis stopped'
    sub = bad ? `${bad.label} failed` : 'A step failed'
  } else if (p.status === 'stopped') {
    heading = 'Stopped'
    sub = 'This analysis was stopped before it finished'
  } else if (done) {
    heading = 'The analysis is finished'
    sub = `All ${total} stages finished`
  } else if (current < 0) {
    heading = 'Getting ready'
    sub = 'The first agent starts shortly'
  } else {
    heading = stageHeading(stages[current].key, org, principal)
    sub = `Stage ${current + 1} of ${total}`
  }
  const left = done ? 0 : 1 - finished / total
  const feed = useMemo(() => feedOf(p?.events, p?.started_at, run), [p, run])
  const cross = stages.find((s) => s.key === 'cross_check')

  return (
    <>
      <section className="band">
        <div className="pad bg">
          <div className="bl">
            {org && (
              <p className="band-who">
                <strong>{org}</strong>
                {principal ? ` as a client for ${principal}` : ''}
              </p>
            )}
            <h1 className="now" aria-live="polite">
              {heading}
            </h1>
            <div className="band-row">
              {elapsed != null && <p className="band-clock num">{minutesSeconds(elapsed)}</p>}
              {sub && <p className="band-sub">{sub}</p>}
              {done && (
                <button type="button" className="btn btn-light" onClick={onFinished}>
                  {failed ? 'See what was found' : 'Open the result'}
                  <Icon name="arrow" />
                </button>
              )}
            </div>
          </div>
          <svg className="hm" viewBox="0 0 512 512" role="img" aria-label={`${finished} of ${total} stages finished`}>
            <path d="M299 113 A191.5 191.5 0 0 0 138 459 Z" fill="#FFFFFF" />
            <path d="M374 52 A191.5 191.5 0 0 1 212 398 Z" fill="none" stroke="#5A566B" strokeWidth="3" strokeDasharray="7 9" />
            <g className="hm-half" style={{ transform: `translate(${-150 * left}px, ${322 * left}px)` }}>
              <path className={done ? undefined : 'hum'} d="M374 52 A191.5 191.5 0 0 1 212 398 Z" fill={failed ? '#A3243A' : '#FF4D2E'} />
            </g>
          </svg>
        </div>
      </section>
      <div className="pad run-body">
        {error && !p && <ErrorState error={error} onRetry={load} />}
        {error && p && (
          <p className="notice" role="status">
            The connection was lost. The page keeps trying; what you see may be a few seconds old.
          </p>
        )}
        <Graph stages={stages} />
        <div className="bot">
          <section aria-labelledby="live-h">
            <h2 id="live-h" className="h-sm">
              Live activity
            </h2>
            <Feed items={feed} />
          </section>
          <aside aria-labelledby="started-h" style={{ alignSelf: 'start' }}>
            <h2 id="started-h" className="h-sm">
              Agents started
            </h2>
            <div className="started-box">
              <Started times={p?.agent_times} crossCheck={cross} />
            </div>
          </aside>
        </div>
        {p?.read_only && (
          <p className="muted" style={{ marginTop: 32 }}>
            You are watching a public sample, read-only. <Link to="/signin">Sign in</Link> to start your own.
          </p>
        )}
      </div>
    </>
  )
}
