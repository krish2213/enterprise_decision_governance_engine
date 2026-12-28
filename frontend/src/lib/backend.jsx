import { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react'

import { accessCode, personName } from './api'

// The free backend sleeps when idle. The shell renders at once; this pings /api/healthz
// on first load (which also wakes the server), backs off from 2 s to 10 s, and gives up
// after 3 minutes with Try again. Pages read `ready` before calling the API.

const BackendContext = createContext(null)
export const GIVE_UP_MS = 180_000
const DELAYS = [2000, 3000, 5000, 8000, 10000]

export function BackendProvider({ children }) {
  const [state, setState] = useState('checking') // checking | starting | ready | unreachable
  const [elapsed, setElapsed] = useState(0)
  const [attempt, setAttempt] = useState(0)
  const started = useRef(Date.now())

  useEffect(() => {
    let cancelled = false
    let timer
    started.current = Date.now()
    const tick = setInterval(() => {
      if (!cancelled) setElapsed(Math.round((Date.now() - started.current) / 1000))
    }, 1000)

    async function ping(n) {
      try {
        const res = await fetch('/api/healthz', { headers: { Accept: 'application/json' } })
        if (res.ok) {
          if (!cancelled) setState('ready')
          clearInterval(tick)
          return
        }
      } catch {
        /* not answering yet */
      }
      if (cancelled) return
      if (Date.now() - started.current > GIVE_UP_MS) {
        setState('unreachable')
        clearInterval(tick)
        return
      }
      setState('starting')
      timer = setTimeout(() => ping(n + 1), DELAYS[Math.min(n, DELAYS.length - 1)])
    }
    setState('checking')
    ping(0)
    return () => {
      cancelled = true
      clearTimeout(timer)
      clearInterval(tick)
    }
  }, [attempt])

  const retry = useCallback(() => setAttempt((a) => a + 1), [])
  return (
    <BackendContext.Provider value={{ state, ready: state === 'ready', elapsed, retry }}>
      {children}
    </BackendContext.Provider>
  )
}

export function useBackend() {
  return useContext(BackendContext)
}

// Whether this tab is signed in (holds a name and a code). The server still checks the
// code on every action.
export function useSession() {
  const read = () => ({ name: personName(), signedIn: Boolean(accessCode()) })
  const [session, setSession] = useState(read)
  useEffect(() => {
    const update = () => setSession(read())
    window.addEventListener('edge-access', update)
    return () => window.removeEventListener('edge-access', update)
  }, [])
  return session
}
