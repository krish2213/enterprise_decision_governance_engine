import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'

import { accessCode, personName } from './api'

// The free backend sleeps when idle. This pings /api/healthz on first load (which also
// wakes the server), backing off from 2 s to 10 s. After 3 minutes the state is
// "unreachable", and it keeps trying every 30 s while the tab is visible. A page that gets
// no answer later calls sleep(), which starts the same waking again.

const BackendContext = createContext(null)
export const GIVE_UP_MS = 180_000
const LATE_MS = 30_000
const PING_MS = 30_000 // one ping waits at most this long
const DELAYS = [2000, 3000, 5000, 8000, 10000]
const SETTLED_MS = 15_000 // awake for less than this: the same outage, so its clock goes on

export function BackendProvider({ children }) {
  const [state, setState] = useState('checking') // checking | starting | ready | unreachable
  const [round, setRound] = useState(0)
  const clock = useRef({ since: Date.now(), tries: 0, readyAt: null })

  useEffect(() => {
    const c = clock.current
    if (c.readyAt != null) return undefined
    let stopped = false
    let busy = null
    let timer
    const late = () => Date.now() - c.since >= GIVE_UP_MS
    const giveUp = setTimeout(() => setState('unreachable'), Math.max(0, c.since + GIVE_UP_MS - Date.now()))

    const next = () => {
      clearTimeout(timer)
      timer = setTimeout(ping, late() ? LATE_MS : DELAYS[Math.min(c.tries - 1, DELAYS.length - 1)])
    }
    async function ping() {
      if (stopped || busy) return
      if (late() && document.visibilityState !== 'visible') return // tried again when it is visible
      c.tries += 1
      busy = new AbortController()
      const limit = setTimeout(() => busy?.abort(), PING_MS)
      let ok = false
      try {
        ok = (await fetch('/api/healthz', { headers: { Accept: 'application/json' }, signal: busy.signal })).ok
      } catch {
        /* not answering yet */
      }
      clearTimeout(limit)
      busy = null
      if (stopped) return
      if (ok) {
        c.readyAt = Date.now()
        clearTimeout(giveUp)
        setState('ready')
        return
      }
      if (!late()) setState('starting')
      next()
    }
    const now = () => {
      if (c.readyAt == null && document.visibilityState === 'visible') ping()
    }
    // A server that has just failed again gets a pause before the next ping.
    if (c.tries) next()
    else ping()
    window.addEventListener('online', now)
    document.addEventListener('visibilitychange', now)
    return () => {
      stopped = true
      busy?.abort()
      clearTimeout(timer)
      clearTimeout(giveUp)
      window.removeEventListener('online', now)
      document.removeEventListener('visibilitychange', now)
    }
  }, [round])

  const restart = useCallback((since, tries) => {
    clock.current = { since, tries, readyAt: null }
    setState(Date.now() - since >= GIVE_UP_MS ? 'unreachable' : 'starting')
    setRound((r) => r + 1)
  }, [])
  const retry = useCallback(() => restart(Date.now(), 0), [restart])
  const sleep = useCallback(() => {
    const c = clock.current
    if (c.readyAt == null) return // already waking
    if (Date.now() - c.readyAt < SETTLED_MS) restart(c.since, c.tries)
    else restart(Date.now(), 0)
  }, [restart])
  const value = useMemo(() => ({ state, ready: state === 'ready', retry, sleep }), [state, retry, sleep])
  return <BackendContext.Provider value={value}>{children}</BackendContext.Provider>
}

export function useBackend() {
  return useContext(BackendContext)
}

const watchOnline = (on) => {
  window.addEventListener('online', on)
  window.addEventListener('offline', on)
  return () => {
    window.removeEventListener('online', on)
    window.removeEventListener('offline', on)
  }
}
export const useOnline = () => useSyncExternalStore(watchOnline, () => navigator.onLine !== false)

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
