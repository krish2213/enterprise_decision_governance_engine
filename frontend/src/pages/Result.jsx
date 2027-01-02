import { ArrowRight, BookOpen, ChevronDown, CircleCheck, CircleDashed, CircleDot, Files, Info, Mails, MessageCircleQuestionMark, RotateCcwClock, SearchX, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import Edge from '../components/Edge'
import EmailDrafts from '../components/EmailDrafts'
import { useMenu } from '../components/Menu'
import PastBanner from '../components/PastBanner'
import { ErrorState } from '../components/States'
import Status from '../components/Status'
import { useSession } from '../lib/backend'
import { OUTCOMES, fullDate, longDate, plural, safeUrl, sentence } from '../lib/format'
import { useApi } from '../lib/useApi'

// The result of a finished analysis (design: 05, 05b, 05c, 05d). Every answer, mark, count
// and time is a field of `run.result`, built by the server (edge/result_view.py); the page
// never works anything out from a sentence.

const NOT_RECORDED = 'Not recorded'

// ── the recommendation and the evidence behind it ──
function Recommends({ outcome }) {
  return (
    <div className="sum-o">
      <p className="sum-k">
        <Edge /> recommends
      </p>
      <p className="sum-v">{outcome ? sentence(outcome) : NOT_RECORDED}</p>
      <div className="scale" aria-hidden="true">
        {OUTCOMES.map((o) => (
          <span key={o} title={sentence(o)} className={o === outcome ? 'on' : undefined} />
        ))}
      </div>
      <p className="scale-ends" aria-hidden="true">
        <span>Do not pursue</span>
        <span>Pursue</span>
      </p>
    </div>
  )
}

const CLAIM_WORDS = { confirmed: 'Confirmed', rejected: 'Rejected', not_checked: 'Not checked' }

function Claims({ claims }) {
  const { open, box, button, toggle } = useMenu()
  const label = claims.length === 1 ? 'See the claim' : `See the ${claims.length} claims`
  return (
    <div className="clm" ref={box}>
      <button ref={button} type="button" className="clm-b" aria-expanded={open} aria-controls="claims" onClick={toggle}>
        {label}
        <ChevronDown size={17} className={open ? 'up' : undefined} />
      </button>
      {open && (
        <div className="clp" id="claims" role="region" aria-label="Claims" tabIndex={0}>
          <p>A claim is one fact this result relies on. Quality Assurance, a second AI model, checked each one against its source.</p>
          <ul>
            {claims.map((c) => (
              <li key={c.id}>
                <Status is={c.status === 'confirmed' ? 'confirmed' : 'notConfirmed'} size={19} />
                <span className="wrap-any">{c.text}</span>
                <span className="muted">{CLAIM_WORDS[c.status]}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  )
}

function Evidence({ evidence, claims }) {
  const scored = evidence.percent != null
  return (
    <div className={`est${scored ? '' : ' est-none'}`}>
      <div>
        <p className="sum-k">Evidence strength</p>
        <p className="sum-v">{scored ? `${evidence.percent}%` : 'Not scored'}</p>
      </div>
      <div>
        {scored && (
          <div className="est-bar" aria-hidden="true">
            <div style={{ width: `${Math.max(0, Math.min(100, evidence.percent))}%` }} />
          </div>
        )}
        <div className="est-t">
          {scored ? evidence.text : (evidence.lines || []).map((l) => <p key={l}>{l}</p>)}
          {claims.length > 0 && <Claims claims={claims} />}
        </div>
      </div>
      {!scored && (
        <span className="nos" aria-hidden="true">
          <SearchX size={40} />
        </span>
      )}
    </div>
  )
}

// ── the five questions ──
const ANSWER_MARKS = { good: ['confirmed', 'Yes'], open: ['notConfirmed', 'Still open'], bad: ['rejected', 'No'] }

function SourceLine({ source }) {
  const url = safeUrl(source?.url)
  if (!source?.label && !source?.extra) return null
  return (
    <p className="ans-s">
      {url ? (
        <a href={url} target="_blank" rel="noopener noreferrer nofollow">
          {source.label || 'Source'}
        </a>
      ) : (
        source.label
      )}
      {source.label && source.extra ? ', ' : ''}
      {source.extra}
    </p>
  )
}

function FiveQuestions({ answers }) {
  return (
    <section className="res-first">
      <h2 className="res-h">
        Five questions <Edge /> asks about every company
      </h2>
      <ul className="ansl">
        {answers.map((a) => {
          const [mark, label] = ANSWER_MARKS[a.state] || ANSWER_MARKS.open
          return (
            <li key={a.key} className="ans">
              <span className="ans-m">
                <Status is={mark} size={24} label={label} />
              </span>
              <div>
                <p className="ans-q">{a.question}</p>
                <p className="ans-a wrap-any">{a.answer}</p>
              </div>
              <div className="ans-p">
                {a.quote ? (
                  <>
                    <span className="ans-quote">{a.quote}</span>
                    <SourceLine source={a.source} />
                    {a.note && <p className="ans-s">{a.note}</p>}
                  </>
                ) : (
                  <>
                    <p className="wrap-any">{a.note}</p>
                    <SourceLine source={a.source} />
                  </>
                )}
              </div>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function FirstCall({ org, questions }) {
  if (!questions.length) return null
  return (
    <section className="res-sec">
      <h2 className="res-h wrap-any">Ask {org} on the first call</h2>
      <ul className="ansl">
        {questions.map((q, i) => (
          <li key={`${q.about}|${i}`} className="qq">
            <MessageCircleQuestionMark size={20} />
            <p className="wrap-any">{q.question}</p>
            {q.meaning && <p className="qq-m wrap-any">{q.meaning}</p>}
          </li>
        ))}
      </ul>
    </section>
  )
}

// ── the email drafts ── signed-in people only, for Pursue and Qualify further.
const DRAFTED = ['Pursue', 'Qualify Further']

function Conversation({ run }) {
  const { data, error, loading, reload } = useApi(`/api/runs/${encodeURIComponent(run.run_id)}/outreach`)
  const [open, setOpen] = useState(false)
  if (error?.status === 404) return null // an analysis from before drafts were saved
  const roles = (data?.decision_makers || []).filter((d) => d.emails?.length)
  const count = roles.reduce((n, d) => n + d.emails.length, 0)
  let title = 'Loading the email drafts'
  let text = null
  if (count) {
    title = `${count} email ${plural(count, 'draft')} for ${roles.length} ${plural(roles.length, 'role')}`
    text = 'Written from the confirmed findings, ready for you to edit.'
  } else if (data) {
    title = 'No email drafts for this prospect'
    text = data.status === 'not_generated' ? 'The drafts didn\u2019t pass every check, so they aren\u2019t shown.' : 'None were saved with this analysis.'
  }
  return (
    <section className="res-sec">
      <h2 className="res-h">Start the conversation</h2>
      {error && !loading ? (
        <ErrorState error={error} onRetry={reload} />
      ) : (
        <div className="mailrow" aria-busy={!data}>
          <Mails size={20} />
          <div>
            <p className="mailrow-t">{title}</p>
            {text && <p className="mailrow-d">{text}</p>}
          </div>
          {count > 0 && (
            <button type="button" className="btn btn-sm" onClick={() => setOpen(true)}>
              View email drafts
            </button>
          )}
        </div>
      )}
      {count > 0 && <EmailDrafts open={open} onClose={() => setOpen(false)} org={run.org_name} roles={roles} contacts={data.contacts} />}
    </section>
  )
}

// ── how edge got here ──
// Each agent's job, in fixed words; what it did in this analysis comes from the server.
const JOBS = {
  ready: 'Prepares the analysis environment.',
  company_analyst: 'Profiles your offering, credentials and limits.',
  client_collector: 'Builds market intelligence on the prospect.',
  client_synthesizer: 'Distils research into needs, rules and timing.',
  scorer: 'Maps your strengths to the prospect\u2019s needs.',
  review: 'Stress-test the opportunity from both sides.',
  researcher: 'Closes critical evidence gaps with targeted research.',
  report: 'Validate the evidence and brief your team.',
  outreach_strategist: 'Equips your team for the first conversation.',
}

const GAP = 1.6 // degrees between two parts
const LEAST = 4 // degrees: a part is never too thin to point at

// The half circle (centre 170,160, radius 130) shared out by seconds.
function arcs(parts) {
  const room = 180 - GAP * (parts.length - 1)
  const total = parts.reduce((s, p) => s + p.seconds, 0)
  const wide = parts.map((p) => Math.max(LEAST, (room * p.seconds) / total))
  const spare = wide.reduce((s, w) => s + w - LEAST, 0)
  const scale = spare > 0 ? (room - LEAST * parts.length) / spare : 0
  const at = (a) => {
    const r = (a * Math.PI) / 180
    return `${(170 + 130 * Math.cos(r)).toFixed(1)} ${(160 - 130 * Math.sin(r)).toFixed(1)}`
  }
  let from = 180
  return parts.map((p, i) => {
    const to = from - (spare > 0 ? LEAST + (wide[i] - LEAST) * scale : room / parts.length)
    const d = `M${at(from)} A130 130 0 0 1 ${at(to)}`
    from = to - GAP
    return { ...p, d }
  })
}

function AgentChart({ agents }) {
  const parts = agents.rows.filter((r) => r.seconds)
  const [picked, setPicked] = useState(null)
  if (!parts.length) return null
  const key = picked || agents.selected
  const cur = parts.find((p) => p.key === key) || parts[0]
  return (
    <div className="who-did">
      <div className="arc">
        <div className="arc-b">
          <svg viewBox="0 0 340 178" role="group" aria-label="Time taken by each agent">
            {arcs(parts).map((p) => {
              const on = p.key === cur.key
              const pick = () => setPicked(p.key)
              return (
                <path
                  key={p.key}
                  d={p.d}
                  role="button"
                  tabIndex={0}
                  aria-pressed={on}
                  aria-label={`${p.name}, ${p.seconds} ${plural(p.seconds, 'second')}`}
                  className={`arc-p${on ? ' on' : p.key === 'ready' ? ' rdy' : ''}`}
                  onClick={pick}
                  onFocus={pick}
                  onMouseEnter={pick}
                  onKeyDown={(e) => {
                    if (e.key !== 'Enter' && e.key !== ' ') return
                    e.preventDefault()
                    pick()
                  }}
                />
              )
            })}
          </svg>
          <p className="arc-n num">{cur.seconds} s</p>
        </div>
        <p className="arc-w">{cur.name}</p>
        <p className="arc-l" aria-hidden="true">
          <span>Selected</span>
          <span>Agents</span>
          {parts.some((p) => p.key === 'ready') && <span>Getting ready</span>}
        </p>
      </div>
      <div className="did" aria-live="polite">
        <p className="did-k">Who did what. Select a part of the chart.</p>
        <p className="did-j">{JOBS[cur.key]}</p>
        {cur.line && <p className="did-l wrap-any">{cur.line}</p>}
      </div>
    </div>
  )
}

const STEP_ICONS = { collected: Files, first: CircleDot, found: BookOpen, looked: BookOpen, challenged: ShieldCheck }
const stepIcon = (s) => STEP_ICONS[s.key] || (s.outcome === 'Insufficient Evidence' ? CircleDashed : CircleCheck)

// A line with the names of the sites the step read set apart.
function withSites(text, sites) {
  let parts = [text]
  for (const site of sites || []) {
    parts = parts.flatMap((p) => (typeof p === 'string' ? p.split(site).flatMap((x, i) => (i ? [<i key={`${site}${i}`} className="site">{site}</i>, x] : [x])) : [p]))
  }
  return parts
}

function GotHere({ agents, steps }) {
  if (!steps.length && !agents.rows.some((r) => r.seconds)) return null
  return (
    <section className="res-sec">
      <h2 className="res-h">
        How <Edge /> got here
      </h2>
      <AgentChart agents={agents} />
      {steps.length > 0 && (
        <ol className="stps">
          {steps.map((s) => {
            const Icon = stepIcon(s)
            return (
              <li key={s.key} className="stp">
                <Icon size={20} />
                <p className="stp-t">{s.title}</p>
                {s.lines.map((l, i) => (
                  <p key={i} className={i ? 'stp-l muted wrap-any' : 'stp-l wrap-any'}>
                    {withSites(l, s.sites)}
                  </p>
                ))}
              </li>
            )
          })}
        </ol>
      )}
    </section>
  )
}

// ── what happens next ──
function Next({ run, signedIn }) {
  const to = `/runs/${encodeURIComponent(run.run_id)}/decision`
  if (run.status === 'awaiting_approval') {
    if (!signedIn) return null
    return (
      <section className="next">
        <div>
          <h2>You&rsquo;ve seen the proof. Decide what happens next.</h2>
          <p>Approve it, change the outcome or reject it.</p>
        </div>
        <Link to={to} className="btn btn-orange">
          Make your decision
          <ArrowRight size={20} />
        </Link>
      </section>
    )
  }
  const { decision, outcome } = run.final || {}
  const what = run.status === 'rejected' ? 'Rejected' : outcome?.changed ? 'Changed' : 'Approved'
  const by = signedIn && decision?.actor ? ` by ${decision.actor}` : ''
  const when = longDate(decision?.created_at)
  return (
    <section className="next">
      <h2 className="wrap-any">{`${what}${by}${when ? `, ${when}` : ''}`}</h2>
      <Link to={to} className="btn">
        See the decision
      </Link>
    </section>
  )
}

export default function Result({ run }) {
  const { signedIn } = useSession()
  const r = run.result
  const panel = new URLSearchParams({ panel: run.org_name, ...(run.principal_name ? { for: run.principal_name } : {}) })
  return (
    <div className="pad res">
      <div className="crumbs">
        <p className="wrap-any">
          <Link to="/runs">Prospects</Link> / {[run.org_name, fullDate(run.started_at)].filter(Boolean).join(', ')}
        </p>
        <Link to={`/runs?${panel}`} className="crumbs-past">
          <RotateCcwClock size={18} />
          See past analyses
        </Link>
      </div>
      <h1 className="res-t wrap-any">{r.headline}</h1>
      <PastBanner latest={r.latest} />
      <section className="sum" aria-label="Summary">
        <Recommends outcome={r.outcome} />
        <Evidence evidence={r.evidence} claims={r.claims} />
      </section>
      {r.missing && (
        <p className="res-miss">
          <Info size={18} />
          {r.missing}
        </p>
      )}
      <FiveQuestions answers={r.answers} />
      <FirstCall org={run.org_name} questions={r.questions} />
      {signedIn && DRAFTED.includes(r.outcome) && <Conversation run={run} />}
      <GotHere agents={r.agents} steps={r.steps} />
      <Next run={run} signedIn={signedIn} />
    </div>
  )
}
