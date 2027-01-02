import { CheckCheck, FileText, Newspaper, Quote, Target, UserCheck } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'

import { confirmedQuote } from '../lib/runWords'
import { useCover, useWait } from '../lib/waits'
import { withEdge } from './Edge'
import EdgeMark from './EdgeMark'

// The loading screens (design: 00). While the server wakes: the two halves close into one
// circle, turn half way and open again, above three lines that take turns. Every other
// wait: what is happening on the left, something worth reading on the right. When it shows
// and for how long is in lib/waits.js. One wait keeps one screen: a server that turns out
// to be asleep only changes the words.

const PROCESS = {
  wake: ['Getting {edge} ready', 'This can take up to a minute.'],
  signin: ['Signing you in', 'Checking your access code.'],
  prospects: ['Opening your prospects', 'Gathering the latest analyses.'],
  audit: ['Opening the audit log', 'Gathering who did what, and why.'],
  errors: ['Preparing the error log', 'Setting out what went wrong, without any code or keys.'],
  save: ['Saving your decision', 'Recording it under your name.'],
  open: ['Opening the result', 'Gathering the proof behind every claim.'],
  start: ['Starting the analysis', 'Handing the prospect to the agents.'],
  zoho: ['Taking you to Zoho', 'Sign in there, then you come straight back.'],
  back: ['Back from Zoho', 'Reading what Zoho returned.'],
}

// While the server wakes, these lines take turns (about 4 seconds each).
const WAKE_LINES = [
  'This can take up to a minute.',
  'Every quote is checked against its source.',
  'You make every final decision.',
]

const LINE_MS = 4200
const LOOP_MS = 5600 // the turn; the halves loop twice in it, so one phase fits both
const BOB_MS = 3000 // the big halves, there and back
const EPOCH = typeof performance !== 'undefined' ? performance.now() : 0

const now = () => (typeof performance !== 'undefined' ? performance.now() : 0)

function useLine(lines) {
  const [i, setI] = useState(0)
  useEffect(() => {
    const t = setInterval(() => setI((x) => (x + 1) % lines.length), LINE_MS)
    return () => clearInterval(t)
  }, [lines])
  return lines[i]
}

// The phase is fixed when a mark first appears (a negative delay into the shared loop) and
// never changes after, so re-renders for new text leave the motion alone.
function usePhase(loop) {
  const [phase] = useState(() => ({ animationDelay: `-${Math.round((now() - EPOCH) % loop)}ms` }))
  return phase
}

function Waking({ title }) {
  const phase = usePhase(LOOP_MS)
  const line = useLine(WAKE_LINES)
  return (
    <div className="ld-wake" role="status" aria-live="polite" aria-busy="true">
      <EdgeMark box="55 55 402 402" className="ld-mark" turn={{ className: 'ld-turn', style: phase }} left={{ className: 'ld-a', style: phase }} right={{ className: 'ld-b', style: phase }} />
      <h1 className="ld-title">{title}</h1>
      {/* Changing lines are for the eye only: a screen reader hears the title once. */}
      <p className="ld-tip" aria-hidden="true">
        <span key={line}>{line}</span>
      </p>
    </div>
  )
}

const HELPS = [
  'How {edge} helps your sales team',
  [
    [Target, 'Focus on the right prospects', 'See who is worth your team\u2019s time before anyone picks up the phone.'],
    [Quote, 'Walk in with proof', 'Every recommendation shows its sources.'],
    [UserCheck, 'Stay in control', '{edge} recommends. Your team makes the decision.'],
  ],
]
const NEXT = [
  'What {edge} does next',
  [
    [FileText, 'Reads your documents', 'Finds what you sell and what you can prove.'],
    [Newspaper, 'Checks the latest news', 'Looks for what the prospect needs right now.'],
    [CheckCheck, 'Tests every claim', 'Anything without proof is marked as open.'],
  ],
]

function Points({ of: [head, points] }) {
  return (
    <div className="pts">
      <p className="ld-head">{withEdge(head)}</p>
      <ul>
        {points.map(([Icon, title, text]) => (
          <li key={title}>
            <Icon size={24} />
            <span>
              <strong>{title}</strong>
              {withEdge(text)}
            </span>
          </li>
        ))}
      </ul>
    </div>
  )
}

function Found({ run, found, process }) {
  return (
    <div className="pts">
      <p className="ld-head">
        {process === 'zoho' ? 'What the lead is built on' : withEdge(`What {edge} found about ${run.org_name}`)}
      </p>
      <p className="ld-quote">
        <span className="sweep">{found.quote}</span>
      </p>
      <p className="ld-src">{[found.source, found.date].filter(Boolean).join(', ')}</p>
    </div>
  )
}

function Waiting({ title, text, process, run }) {
  const starting = process === 'start'
  const phase = usePhase(BOB_MS)
  const found = starting ? null : confirmedQuote(run)
  return (
    <div className="ld-wait" aria-busy="true">
      <div className="ld-cut" aria-hidden="true" />
      <EdgeMark box="0 0 512 512" className="ld-big" left={{ className: 'bob-a', style: phase }} right={{ className: 'bob-b', style: phase }} />
      <div className="ld-left" role="status" aria-live="polite">
        <h1>{title}</h1>
        <p>{text}</p>
      </div>
      <div className="ld-right">{found ? <Found run={run} found={found} process={process} /> : <Points of={starting ? NEXT : HELPS} />}</div>
    </div>
  )
}

// The one loading screen, over everything (a manual popover sits above an open dialog). The
// quote comes from an analysis that is already loaded; nothing is requested to fill it.
export function LoadingScreen() {
  const { words, phase, wake } = useCover()
  const ref = useRef(null)
  useLayoutEffect(() => {
    if (phase === 'in') ref.current.showPopover()
  }, [phase])
  if (!phase) return null
  const [title, text] = PROCESS[wake ? 'wake' : words.process]
  const heading = withEdge((!wake && words.title) || title)
  return (
    <div ref={ref} popover="manual" className={`ld-screen${phase === 'out' ? ' out' : ''}`}>
      {words.process === 'wake' ? <Waking title={heading} /> : <Waiting title={heading} text={(!wake && words.sub) || text} process={wake ? 'wake' : words.process} run={words.run} />}
    </div>
  )
}

// A page, or a part of one, that has nothing to show yet.
export default function Loading(words) {
  useWait(true, words)
  return null
}
