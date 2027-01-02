import { CheckCheck, FileText, Newspaper, Quote, Target, UserCheck } from 'lucide-react'
import { useEffect, useState } from 'react'
import { createPortal } from 'react-dom'

import { confirmedQuote } from '../lib/sources'
import { withEdge } from './Edge'
import EdgeMark from './EdgeMark'

// The loading screens (design: 00). While the server wakes: the two halves close into one
// circle, turn half way and open again, above three lines that take turns. Every other
// wait: what is happening on the left, something worth reading on the right. Both cover
// the window, so every loading step sits in the same place.
//
// No flashing: a loading screen appears only after 300 ms. When one follows another, the
// new one shows at once and joins the loop where the last one was; a change of text never
// touches the mark.

export const PROCESS = {
  wake: ['Getting {edge} ready', 'This can take up to a minute.'],
  signin: ['Signing you in', 'Checking your access code.'],
  open: ['Opening the result', 'Gathering the proof behind every claim.'],
  start: ['Starting the analysis', 'Handing the prospect to the agents.'],
  zoho: ['Taking you to Zoho', 'Sign in there, then you come straight back.'],
  back: ['Back from Zoho', 'Reading what Zoho returned.'],
  report: ['Preparing your report', 'Setting out the evidence and your decision.'],
}

// While the server wakes, these lines take turns (about 4 seconds each).
export const WAKE_LINES = [
  'This can take up to a minute.',
  'Every quote is checked against its source.',
  'You make every final decision.',
]

export const DELAY_MS = 300
const LINE_MS = 4200
const LOOP_MS = 5600 // the turn; the halves loop twice in it, so one phase fits both
const BOB_MS = 3000 // the big halves, there and back
const EPOCH = typeof performance !== 'undefined' ? performance.now() : 0
let onScreen = 0 // loading screens showing now
let lastSeen = -Infinity // when the last one left the screen

const now = () => (typeof performance !== 'undefined' ? performance.now() : 0)
const following = () => onScreen > 0 || now() - lastSeen < 500

function useShown() {
  const [shown, setShown] = useState(following)
  useEffect(() => {
    if (shown) return undefined
    const t = setTimeout(() => setShown(true), DELAY_MS)
    return () => clearTimeout(t)
  }, [shown])
  useEffect(() => {
    if (!shown) return undefined
    onScreen += 1
    return () => {
      onScreen -= 1
      lastSeen = now()
    }
  }, [shown])
  return shown
}

function useLine(lines) {
  const [i, setI] = useState(0)
  useEffect(() => {
    if (!lines) return undefined
    const t = setInterval(() => setI((x) => (x + 1) % lines.length), LINE_MS)
    return () => clearInterval(t)
  }, [lines])
  return lines ? lines[i] : null
}

// The phase is fixed when a mark first appears (a negative delay into the shared loop) and
// never changes after, so re-renders for new text leave the motion alone.
function usePhase(loop) {
  const [phase] = useState(() => ({ animationDelay: `-${Math.round((now() - EPOCH) % loop)}ms` }))
  return phase
}

function Waking({ title, line }) {
  const phase = usePhase(LOOP_MS)
  return (
    <div className="ld-screen ld-wake" role="status" aria-live="polite" aria-busy="true">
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

function Found({ run, found }) {
  return (
    <div className="pts">
      <p className="ld-head">
        {withEdge('What {edge} found about ')}
        {run.org_name}
      </p>
      <p className="ld-quote">
        <span className="sweep">{found.quote}</span>
      </p>
      <p className="ld-src">{[found.source, found.date].filter(Boolean).join(', ')}</p>
    </div>
  )
}

function Waiting({ title, text, starting, run }) {
  const phase = usePhase(BOB_MS)
  const found = starting ? null : confirmedQuote(run)
  return (
    <div className="ld-screen ld-wait" aria-busy="true">
      <div className="ld-cut" aria-hidden="true" />
      <EdgeMark box="0 0 512 512" className="ld-big" left={{ className: 'bob-a', style: phase }} right={{ className: 'bob-b', style: phase }} />
      <div className="ld-left" role="status" aria-live="polite">
        <h1>{title}</h1>
        <p>{text}</p>
      </div>
      <div className="ld-right">{found ? <Found run={run} found={found} /> : <Points of={starting ? NEXT : HELPS} />}</div>
    </div>
  )
}

// `run` is an analysis that is already loaded on the page, for the quote; nothing is ever
// requested to fill this screen. Drawn on the body, so a page fading in never fades it.
export default function Loading({ process = 'wake', title, sub, run }) {
  const waking = process === 'wake'
  const [h, s] = PROCESS[process] || PROCESS.wake
  const line = useLine(waking ? WAKE_LINES : null)
  const shown = useShown()
  if (!shown) return null
  const heading = withEdge(title || h)
  return createPortal(waking ? <Waking title={heading} line={line} /> : <Waiting title={heading} text={sub || s} starting={process === 'start'} run={run} />, document.body)
}
