import { useEffect, useState } from 'react'

// Whether a media query matches now; follows changes (rotation, resizing).
export function useMedia(query) {
  const get = () => typeof window !== 'undefined' && Boolean(window.matchMedia?.(query).matches)
  const [matches, setMatches] = useState(get)
  useEffect(() => {
    const mq = window.matchMedia?.(query)
    if (!mq) return undefined
    const on = () => setMatches(mq.matches)
    on()
    mq.addEventListener('change', on)
    return () => mq.removeEventListener('change', on)
  }, [query])
  return matches
}
