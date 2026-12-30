import { useEffect, useState } from 'react'

// The loading screen (design: signin/loading.html): the two halves close into one
// circle, the circle turns half way, they open again; below, the real process and one
// line. It covers the window, so every loading step sits in the same place.
//
// No flashing: it appears only after 300 ms. When one loading screen follows another,
// the new one shows at once and joins the loop where the last one was, so nothing
// restarts or jumps; a change of text never touches the mark.

export const PROCESS = {
  wake: ['Getting edge ready', 'This can take up to a minute.'],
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

// The mark. Its phase is fixed when it first appears (a negative delay into the shared
// loop) and never changes after, so re-renders for new text leave the motion alone.
function Spinner() {
  const [phase] = useState(() => ({ animationDelay: `-${Math.round((now() - EPOCH) % LOOP_MS)}ms` }))
  return (
    <svg className="ld-mark" viewBox="55 55 402 402" aria-hidden="true" focusable="false">
      <g className="ld-turn" style={phase}>
        <path className="ld-a" style={phase} d="M299 113 A191.5 191.5 0 0 0 138 459 Z" fill="#14121F" />
        <path className="ld-b" style={phase} d="M374 52 A191.5 191.5 0 0 1 212 398 Z" fill="#FF4D2E" />
      </g>
    </svg>
  )
}

export default function Loading({ process = 'wake', title, sub }) {
  const [h, s] = PROCESS[process] || PROCESS.wake
  const rotating = process === 'wake' && !sub ? WAKE_LINES : null
  const line = useLine(rotating)
  const shown = useShown()
  const heading = title || h
  return (
    <div className="ld-screen" role="status" aria-live="polite" aria-busy="true" data-shown={shown || undefined}>
      {shown && (
        <>
          <Spinner />
          <h1 className="ld-title">{heading}</h1>
          {rotating ? (
            // Changing lines are for the eye only: a screen reader hears the title once.
            <p className="ld-tip" aria-hidden="true">
              <span key={line}>{line}</span>
            </p>
          ) : (
            <p className="ld-tip">
              <span>{sub || s}</span>
            </p>
          )}
        </>
      )}
    </div>
  )
}
