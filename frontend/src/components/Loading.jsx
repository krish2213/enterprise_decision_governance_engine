import { useEffect, useState } from 'react'

// The two-halves loading screen. `title` is the real process ("Waking up the server",
// "Starting the analysis", ...). A quote is shown only when real run data is at hand;
// without one the layout stays balanced (text left, the mark centred).

export const PROCESS = {
  wake: ['Waking up the server', 'It sleeps when nobody is using it.'],
  signin: ['Signing you in', 'Checking your access code.'],
  open: ['Opening the result', 'Gathering the proof behind every claim.'],
  start: ['Starting the analysis', 'Handing the prospect to the agents.'],
  zoho: ['Taking you to Zoho', 'Sign in there, then you come straight back.'],
  back: ['Back from Zoho', 'Reading what Zoho returned.'],
  report: ['Preparing your report', 'Setting out the evidence and your decision.'],
}

export function Mark({ className = 'bigm', moving = true }) {
  return (
    <svg className={className} viewBox="0 0 512 512" aria-hidden="true">
      <path d="M299 113 A191.5 191.5 0 0 0 138 459 Z" fill="#14121F" />
      <path className={moving ? 'slide2' : undefined} d="M374 52 A191.5 191.5 0 0 1 212 398 Z" fill="#FF4D2E" />
    </svg>
  )
}

function useSeconds(active) {
  const [s, setS] = useState(0)
  useEffect(() => {
    if (!active) return undefined
    const start = Date.now()
    const t = setInterval(() => setS(Math.round((Date.now() - start) / 1000)), 1000)
    return () => clearInterval(t)
  }, [active])
  return s
}

export default function Loading({ process = 'wake', title, sub, quote, elapsed, showElapsed = true }) {
  const [h, s] = PROCESS[process] || PROCESS.wake
  const own = useSeconds(elapsed === undefined)
  const secs = elapsed ?? own
  return (
    <div className="scene" role="status" aria-live="polite">
      <div className="cut" aria-hidden="true" />
      <Mark />
      <div style={{ position: 'relative', gridColumn: 1 }}>
        <h1 className="lh">{title || h}</h1>
        <p className="ls">{sub || s}</p>
        {showElapsed && secs >= 3 && (
          <p className="elapsed num">
            {secs} s
          </p>
        )}
      </div>
      {quote ? (
        <div style={{ position: 'relative', gridColumn: 3 }}>
          {quote.lead && <p style={{ margin: '0 0 16px', fontSize: 18, fontWeight: 500 }}>{quote.lead}</p>}
          <p className="quote">
            <span className="sweep">{quote.text}</span>
          </p>
          {quote.source && <p style={{ margin: '18px 0 0', color: 'var(--muted)' }}>{quote.source}</p>}
        </div>
      ) : (
        <div aria-hidden="true" style={{ gridColumn: 3 }} />
      )}
    </div>
  )
}
