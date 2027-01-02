import { ArrowRight, CircleStop, FileText, Plus, RotateCw, ScrollText, WifiOff } from 'lucide-react'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import Dialog from '../components/Dialog'
import { withEdge } from '../components/Edge'
import EdgeMark from '../components/EdgeMark'
import PageFailure from '../components/PageFailure'
import Status from '../components/Status'
import { BusyButton } from '../components/Wait'
import { AGENT_ICONS, AGENT_NAMES, NODES, eventWords, stageHeading } from '../lib/agents'
import { api, failureText, personName } from '../lib/api'
import { useOnline, useSession } from '../lib/backend'
import { friendlyMessage } from '../lib/errorWords'
import { clock, minutesSeconds } from '../lib/format'
import { startAnalysis } from '../lib/start'
import { usePoll } from '../lib/useApi'
import { useWait } from '../lib/waits'

// An analysis while it runs, and for good when it failed or was stopped (design: 04, 04b,
// 04c, 04d, 04f). What it shows comes from the saved status alone: running, stopping,
// finished, failed or stopped; a lost connection is laid over the last known status. Once
// the analysis has ended nothing changes the page any more.

const POLL_MS = 4000
const WAIT_MS = 15_000 // a check without an answer by then counts as no answer
const FEED = 8

// Map geometry from the design (1232 x 316): circle left and top, name left and top (and width).
const POS = {
  company_analyst: [26, 36, -15, 126],
  client_collector: [26, 196, -15, 286],
  client_synthesizer: [216, 196, 175, 286],
  scorer: [406, 116, 365, 206],
  advocate: [596, 36, 555, 126],
  skeptic: [596, 196, 555, 286],
  cross_check: [786, 116, 770, 206, 100], // in two lines, clear of the way back
  researcher: [966, 196, 925, 286],
  reporter: [966, 36, 925, 126],
  outreach_strategist: [1138, 36, 1097, 126],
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
const WORDS = { run: 'running', fin: 'finished', bad: 'couldn\u2019t finish', cut: 'not finished', wait: 'waiting', skip: 'skipped' }

const TERMINAL = { failed: 'failed', stopped: 'stopped' }
export const stateOf = (p) => (p.running ? 'running' : TERMINAL[p.status] || 'finished')

// Each agent's look on the map: run, fin, bad (the agent saved with the failure), cut (it
// was working when the analysis ended), skip or wait. `again`: Quality Assurance checks
// once more, inside the Researcher's stage.
function nodeStates(p, state) {
  const order = (p.stages || []).map((s) => s.key)
  const by = Object.fromEntries((p.stages || []).map((s) => [s.key, s.status]))
  const saved = state === 'failed' ? p.failure?.agent : null
  const bad = NODES.find((n) => n.key === (saved === 'auditor' ? 'reporter' : saved))
  const again = state === 'running' && by.research === 'running' && p.current_agent === 'cross_check'
  const st = {}
  for (const n of NODES) {
    const s = by[n.stage]
    let look = { running: 'run', done: 'fin', failed: 'cut', stopped: 'cut', skipped: 'skip' }[s] || 'wait'
    if (bad === n) look = 'bad'
    else if (bad && order.indexOf(n.stage) > order.indexOf(bad.stage)) look = 'wait'
    else if (bad && n.stage === bad.stage) look = 'cut'
    if (again && n.key === 'cross_check') look = 'run'
    if (again && n.key === 'researcher') look = 'fin'
    st[n.key] = look
  }
  const checks = (p.events || []).filter((e) => e.agent === 'cross_check').length
  return { st, again, returned: again || checks > 1 }
}

// The ring around an agent that is working: an orange and an ink arc on the map, one
// orange arc in the list.
function Ring({ small }) {
  return (
    <svg viewBox="0 0 100 100" className={`ring${small ? ' ring-s' : ''}`} aria-hidden="true">
      <path d="M50 4 A46 46 0 0 1 96 50" fill="none" stroke="#FF4D2E" strokeWidth={small ? 9 : 6} strokeLinecap="round" />
      {!small && <path d="M50 96 A46 46 0 0 1 4 50" fill="none" stroke="#14121F" strokeWidth="6" strokeLinecap="round" />}
    </svg>
  )
}

function Graph({ map: { st, again, returned }, stopped }) {
  const reached = (k) => ['fin', 'run', 'bad', 'cut'].includes(st[k])
  const lines = EDGES.map(([a, b, d]) => {
    const back = a === 'researcher' // the way back is taken only when the claims are checked again
    const into = b === 'cross_check' && !back
    const on = st[b] === 'run' && reached(a) && (back ? again : !(into && again))
    const was = reached(a) && reached(b) && (!back || returned)
    return { d, on, was }
  })
  const describe = NODES.map((n) => `${n.name}: ${WORDS[st[n.key]]}`).join('; ')
  return (
    <div className="gwrap">
      <div className="graph" role="img" aria-label={`Agents and how work passes between them. ${describe}.`}>
        <svg viewBox="0 0 1232 316" aria-hidden="true" className="graph-lines">
          {lines.map(({ d, on, was }) => (
            <path key={d} d={d} fill="none" stroke={on ? '#FF4D2E' : was ? '#14121F' : '#D3D7E2'} strokeWidth={on ? 4 : 2.5} strokeLinejoin="round" style={{ transition: 'stroke .4s' }} />
          ))}
        </svg>
        {lines.map(({ d, on }) => on && <span key={d} className="pk" aria-hidden="true" style={{ offsetPath: `path('${d}')` }} />)}
        {NODES.map((n) => {
          const s = st[n.key]
          const [x, y, lx, ly, width] = POS[n.key]
          return (
            <div key={n.key}>
              <div className={`node ${s}`} style={{ left: x, top: y }}>
                <span className="node-c">
                  <n.icon size={28} />
                </span>
                {s === 'run' && <Ring />}
                {(s === 'fin' || s === 'bad') && (
                  <span className="tk node-tick">
                    <Status is={s === 'bad' ? 'rejected' : 'confirmed'} size={24} tone={s === 'fin' ? 'orange' : undefined} />
                  </span>
                )}
              </div>
              <p className={`node-l ${s}${stopped && s === 'cut' ? ' held' : ''}`} style={{ left: lx, top: ly, width }}>
                <span>
                  {n.name}
                  {s === 'skip' && ' (skipped)'}
                </span>
              </p>
            </div>
          )
        })}
      </div>
    </div>
  )
}

// The latest lines, newest first. Older analyses repeat an outcome line; it shows once.
function feedOf(p, run) {
  const out = []
  const seen = new Set()
  for (const e of p.events || []) {
    const w = eventWords(e, run)
    if (!w.text || w.text === out.at(-1)?.text || (e.kind === 'milestone' && seen.has(w.text))) continue
    seen.add(w.text)
    const secs = e.at ? (new Date(e.at) - new Date(p.started_at)) / 1000 : null
    out.push({ ...w, key: `${e.at}|${w.text}`, at: secs })
  }
  return out.reverse().slice(0, FEED)
}

function Feed({ items, live }) {
  if (!items.length) return <p className="muted">{live ? 'Nothing has happened yet. Activity appears here as the agents work.' : 'No activity was recorded.'}</p>
  return (
    <ol className="feed">
      {items.map((f, i) => (
        <li key={f.key} className={`enter${i ? '' : ' first'}${f.tone ? ' alert' : !i && live ? ' live' : ''}`}>
          <span className="feed-i">
            <f.icon size={22} strokeWidth={2.2} />
          </span>
          <span className="feed-x wrap-any" title={f.text}>
            {f.text}
          </span>
          <span className="feed-t">{f.at != null && f.at >= 0 ? minutesSeconds(f.at) : ''}</span>
        </li>
      ))}
    </ol>
  )
}

// One row per agent that started, in the map's order and with its names.
function Started({ p, st }) {
  const at = Object.fromEntries((p.agent_times || []).map((t) => [t.agent, t.started_at]))
  at.cross_check = (p.stages || []).find((s) => s.key === 'cross_check')?.started_at
  const rows = NODES.filter((n) => at[n.key])
  if (!rows.length) return <p className="muted">No agent has started yet.</p>
  return (
    <ol className="started">
      {rows.map((n) => {
        const AgentIcon = AGENT_ICONS[n.key] || FileText
        const s = st[n.key]
        return (
          <li key={n.key} className={`enter ${s}`}>
            <span className="started-i">
              {s === 'run' && <Ring small />}
              <AgentIcon size={19} />
            </span>
            <span>
              {AGENT_NAMES[n.key]}
              {(s === 'run' || s === 'bad') && <span className="sr-only"> ({WORDS[s]})</span>}
            </span>
            <span className="started-t">{clock(at[n.key])}</span>
          </li>
        )
      })}
    </ol>
  )
}

// The saved progress, asked for again while the analysis runs. Answers that arrive out of
// order, or after the ending, are dropped.
function useProgress(path, first) {
  const [{ p, at }, setP] = useState(() => ({ p: first, at: Date.now() }))
  const [error, setError] = useState(null)
  const turn = useRef(0)
  const over = useRef(!first.running)
  const load = useCallback(async () => {
    const mine = ++turn.current
    try {
      const data = await api(path, { timeout: WAIT_MS })
      if (mine !== turn.current || over.current) return
      over.current = !data.running
      setP({ p: data, at: Date.now() })
      setError(null)
    } catch (e) {
      if (mine === turn.current && !over.current) setError(e)
    }
  }, [path])
  usePoll(load, POLL_MS, p.running && error?.kind !== 'not_found')
  return { p, at, error: p.running ? error : null, load }
}

// Seconds since the analysis was created: the server's count, ticking while `on`.
function useSeconds(base, at, on) {
  const [now, setNow] = useState(at)
  useEffect(() => {
    if (!on) return undefined
    const tick = () => setNow(Date.now())
    tick()
    const t = setInterval(tick, 1000)
    return () => clearInterval(t)
  }, [on])
  return base == null ? null : base + Math.max(0, now - at) / 1000
}

function StopDialog({ open, onClose, org, path, onAsked, onLate }) {
  const [sending, setSending] = useState(false)
  const [failed, setFailed] = useState(false)
  const busy = useRef(false)
  useEffect(() => {
    if (open) setFailed(false)
  }, [open])
  async function stop() {
    if (busy.current) return
    busy.current = true
    setSending(true)
    setFailed(false)
    try {
      await api(path, { method: 'POST', body: { actor: personName() }, timeout: WAIT_MS })
      onAsked()
    } catch (e) {
      if (e.status === 409) onLate()
      else setFailed(true)
    }
    busy.current = false
    setSending(false)
  }
  return (
    <Dialog open={open} onClose={onClose} labelledBy="stop-h" className="stop-dlg">
      <h2 id="stop-h">Stop this analysis?</h2>
      <p>{`${org} won\u2019t get a result, and this can\u2019t be undone. It still counts as one of today\u2019s analyses.`}</p>
      {failed && (
        <p className="error-text" role="alert">
          This couldn&rsquo;t be stopped. Try again.
        </p>
      )}
      <div className="band-btns">
        <BusyButton className="btn btn-dark" busy={sending} onClick={stop}>
          Stop analysis
        </BusyButton>
        <button type="button" className="btn" onClick={onClose}>
          Keep going
        </button>
      </div>
    </Dialog>
  )
}

function FailedButtons({ runId, run, failure }) {
  const navigate = useNavigate()
  const [starting, setStarting] = useState(false)
  const [refusal, setRefusal] = useState(null)
  const busy = useRef(false)
  useWait(starting, { process: 'start', sub: `Handing ${run.org_name} to the agents.`, line: false })
  async function again() {
    if (busy.current) return
    busy.current = true
    setStarting(true)
    setRefusal(null)
    try {
      const id = await startAnalysis({ again_from: runId, actor: personName() }, run.org_name)
      navigate(`/runs/${encodeURIComponent(id)}`) // the button stays off until it opens
    } catch (e) {
      if (e.kind === 'files_gone') {
        navigate('/new', { state: { again: { company: e.body.principal_company_name || run.principal_name, prospect: e.body.org_name || run.org_name } } })
        return
      }
      busy.current = false
      setStarting(false)
      setRefusal(e)
    }
  }
  const other = refusal?.kind === 'active_run' && refusal.body?.run_id
  return (
    <>
      <div className="band-btns">
        <BusyButton className="btn btn-orange" busy={starting} icon={RotateCw} size={19} onClick={again}>
          Start again
        </BusyButton>
        {failure?.error_id != null && (
          <Link to={`/runs/${encodeURIComponent(runId)}/errors`} className="btn btn-band">
            <ScrollText size={19} />
            See what happened
          </Link>
        )}
      </div>
      {refusal && (
        <p className="band-refusal" role="alert">
          {friendlyMessage(refusal)} {other && <Link to={`/runs/${encodeURIComponent(other)}`}>Watch it</Link>}
        </p>
      )}
    </>
  )
}

export default function Running({ runId, run, first, opening, onFinished }) {
  const id = encodeURIComponent(runId)
  const { signedIn } = useSession()
  const online = useOnline()
  const { p, at, error, load } = useProgress(`/api/runs/${id}/progress`, first)
  const [asking, setAsking] = useState(false)
  const [asked, setAsked] = useState(false)
  const stopLine = useRef(null)

  const state = stateOf(p)
  const running = state === 'running'
  const lost = running && (!online || error?.kind === 'network' ? 'connection' : error ? 'server' : null)
  const live = running && !lost
  const stopping = running && (p.stopping || asked)
  const canStop = live && signedIn && !stopping
  const secs = useSeconds(p.elapsed_seconds, at, live)
  const map = useMemo(() => nodeStates(p, state), [p, state])
  const feed = useMemo(() => feedOf(p, run), [p, run])

  useEffect(() => {
    if (!canStop) setAsking(false)
  }, [canStop])
  useEffect(() => {
    if (asked) stopLine.current?.focus() // the button that had the focus is gone
  }, [asked])

  if (error?.kind === 'not_found') return <PageFailure error={error} />

  const stages = p.stages || []
  const total = stages.length || 9
  const done = state === 'finished' ? total : stages.filter((s) => ['done', 'skipped', 'failed'].includes(s.status) && (running || s.status !== 'failed')).length
  let current = stages.findIndex((s) => s.status === 'running')
  if (current < 0) current = Math.min(done, total - 1)
  const org = run.org_name
  const time = secs != null ? minutesSeconds(running ? secs : p.elapsed_seconds) : ''

  const heading = {
    running: stageHeading(stages[current]?.key, org, run.principal_name),
    finished: 'The analysis is finished',
    stopped: 'Analysis stopped',
    failed: 'The analysis couldn\u2019t be completed',
  }[state]
  const sub = {
    running: `Stage ${current + 1} of ${total}${time && `, running for ${time}`}`,
    finished: `All ${total} stages finished${time && ` in ${time}`}`,
    stopped: `Stopped${time && ` after ${time}`}. No result was created.`,
    failed: failureText(p.failure),
  }[state]

  // The halves: far apart at the start, closer with each finished stage, one circle at 9 of 9.
  const way = (2 * done) / total - 1
  const shift = (sign) => ({ className: 'hm-half', style: { transform: `translate(${(sign * 18.3 * way).toFixed(1)}px, ${(sign * -39.4 * way).toFixed(1)}px)` } })
  const hum = (side) => ({ className: live ? `hum-${side}` : undefined })

  return (
    <>
      <section className="band">
        <div className="pad bg">
          <div className="bl">
            <p className="band-who wrap-any">
              <strong>{org}</strong>
              {run.principal_name ? ` as a client for ${run.principal_name}` : ''}
            </p>
            <h1 className="now" aria-live="polite">
              {heading}
            </h1>
            {lost ? (
              <p className="band-sub" role="status">
                {lost === 'connection' ? (
                  <>
                    <WifiOff size={20} aria-hidden="true" />
                    Connection lost. The analysis is still running, and this page will catch up.
                  </>
                ) : (
                  withEdge('{edge} isn\u2019t answering. This page tries again on its own.')
                )}
              </p>
            ) : (
              <p className="band-sub">{sub}</p>
            )}
            <div className="band-act">
              {state === 'finished' && (
                <BusyButton className="btn btn-light" busy={opening} after={ArrowRight} onClick={onFinished}>
                  Open the result
                </BusyButton>
              )}
              {canStop && (
                <button type="button" className="btn btn-band" aria-haspopup="dialog" onClick={() => setAsking(true)}>
                  <CircleStop size={19} />
                  Stop analysis
                </button>
              )}
              {stopping && (
                <p className="band-stopping" role="status" tabIndex={-1} ref={stopLine}>
                  <CircleStop size={19} aria-hidden="true" />
                  Stopping after the current step
                </p>
              )}
              {state === 'stopped' && signedIn && (
                <Link to="/new" className="btn btn-orange">
                  <Plus size={19} />
                  Start a new analysis
                </Link>
              )}
              {state === 'failed' && signedIn && <FailedButtons runId={runId} run={run} failure={p.failure} />}
            </div>
          </div>
          <EdgeMark box="0 0 512 512" className="hm" dark label={`${done} of ${total} stages finished`} apart={[shift(1), shift(-1)]} left={hum('a')} right={hum('b')} />
        </div>
      </section>
      <div className="pad run-body">
        <Graph map={map} stopped={state === 'stopped'} />
        <div className="bot">
          <section aria-labelledby="live-h">
            <div className="feed-h">
              <h2 id="live-h">Live activity</h2>
              {signedIn && (
                <p>
                  Detailed logs for each agent are in the <Link to={`/audit?run=${id}`}>Audit log</Link>
                </p>
              )}
            </div>
            <Feed items={feed} live={live} />
          </section>
          <aside aria-labelledby="started-h">
            <div className="feed-h">
              <h2 id="started-h">Agents started</h2>
            </div>
            <div className="started-box">
              <Started p={p} st={map.st} />
            </div>
          </aside>
        </div>
        {p.read_only && (
          <p className="muted" style={{ marginTop: 32 }}>
            You are watching a public sample, read-only. <Link to="/signin">Sign in</Link> to start your own.
          </p>
        )}
      </div>
      <StopDialog
        open={asking && canStop}
        onClose={() => setAsking(false)}
        org={org}
        path={`/api/runs/${id}/stop`}
        onAsked={() => {
          setAsked(true)
          load()
        }}
        onLate={() => {
          setAsking(false)
          load()
        }}
      />
    </>
  )
}
