import { Copy } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import Edge from './Edge'
import EdgeMark from './EdgeMark'

// A touch screen whose shorter side is under 600 px. The screen's own size, never the
// window's, so a small or zoomed laptop window works as usual.
export function onPhone() {
  const touch = window.matchMedia?.('(pointer: coarse)').matches
  return Boolean(touch) && Math.min(window.screen.width, window.screen.height) < 600
}

export default function Phone() {
  const [said, setSaid] = useState('Copy the link')
  const timer = useRef(null)
  useEffect(() => () => clearTimeout(timer.current), [])
  async function copy() {
    let words = 'Link copied'
    try {
      await navigator.clipboard.writeText(window.location.href)
    } catch {
      words = 'Couldn\u2019t copy'
    }
    setSaid(words)
    clearTimeout(timer.current)
    timer.current = setTimeout(() => setSaid('Copy the link'), 1800)
  }
  return (
    <main className="phone">
      <img src="/brand/edge-logo-dark.svg" alt="edge" />
      <div className="phone-mark">
        <EdgeMark dark left={{ className: 'phone-a' }} right={{ className: 'phone-b' }} />
      </div>
      <h1>Better on a bigger screen</h1>
      <p>
        Open <Edge /> on a laptop, desktop or tablet to see which companies are worth your team&rsquo;s time, and why.
      </p>
      <button type="button" onClick={copy}>
        <Copy size={19} />
        <span aria-live="polite">{said}</span>
      </button>
    </main>
  )
}
