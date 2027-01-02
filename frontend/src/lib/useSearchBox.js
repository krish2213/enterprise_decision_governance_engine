import { useEffect, useRef, useState } from 'react'

const PAUSE_MS = 300

// A search box that the address follows after a short pause, and that follows the address
// (Back). What the box itself put in the address never comes back over newer typing.
export function useSearchBox(q, apply) {
  const [text, setText] = useState(q)
  const sent = useRef(q)
  const run = useRef(apply)
  run.current = apply
  useEffect(() => {
    if (q !== sent.current) setText(q)
    sent.current = q
  }, [q])
  useEffect(() => {
    if (text.trim() === q) return undefined
    const t = setTimeout(() => {
      sent.current = text.trim()
      run.current(text.trim())
    }, PAUSE_MS)
    return () => clearTimeout(t)
  }, [text, q])
  return [text, setText]
}
