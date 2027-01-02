import { createContext, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { matchPath, useLocation, useNavigationType } from 'react-router-dom'

import { api } from './api'
import { ANSWER_MS, useWait } from './waits'

// Moving between pages. Opening an analysis from inside edge keeps the current page, with
// a thin line under the header, until its data is there; the page then opens with that
// data. Any other page opens at once. An address opened directly loads on the page itself.

const OpeningContext = createContext({ loaded: {}, forget: () => {} })

// What an analysis page reads first.
function firstPaths(pathname) {
  for (const [pattern, ...more] of [['/runs/:id', 'progress'], ['/runs/:id/decision'], ['/runs/:id/errors', 'errors']]) {
    const m = matchPath(pattern, pathname)
    if (!m) continue
    const run = `/api/runs/${encodeURIComponent(m.params.id)}`
    return [run, ...more.map((x) => `${run}/${x}`)]
  }
  return []
}

// The address to show now: it follows the browser's, except while an analysis loads.
export function OpeningProvider({ ready, children }) {
  const location = useLocation()
  const type = useNavigationType()
  const [view, setView] = useState({ location, type, loaded: {} })
  const moved = location.key !== view.location.key || location.pathname !== view.location.pathname || location.search !== view.location.search
  const samePage = location.pathname === view.location.pathname
  const waits = moved && ready && !samePage && firstPaths(location.pathname).length > 0
  useWait(waits, { process: location.pathname.endsWith('/errors') ? 'errors' : 'open' })
  if (moved && !waits) setView({ location, type, loaded: samePage ? view.loaded : {} })

  useEffect(() => {
    if (!waits) return undefined
    const ctrl = new AbortController()
    const paths = firstPaths(location.pathname)
    const get = (p) =>
      api(p, { signal: ctrl.signal, timeout: ANSWER_MS }).then(
        (data) => ({ data }),
        (error) => ({ error }),
      )
    Promise.all(paths.map(get)).then((answers) => {
      if (ctrl.signal.aborted) return
      setView({ location, type, loaded: Object.fromEntries(paths.map((p, i) => [p, answers[i]])) })
    })
    return () => ctrl.abort()
  }, [waits, location, type])

  const forget = useCallback(() => setView((v) => ({ ...v, loaded: {} })), [])
  // A page that comes back after the server slept asks again.
  useEffect(() => {
    if (!ready) forget()
  }, [ready, forget])
  usePageScroll(view)
  const value = useMemo(() => ({ loaded: view.loaded, forget }), [view.loaded, forget])
  return <OpeningContext.Provider value={value}>{children(view.location)}</OpeningContext.Provider>
}

export const useOpening = () => useContext(OpeningContext)
// { data } or { error } read while the page was opening, or undefined.
export const useLoaded = (path) => useContext(OpeningContext).loaded[path]

// ── scroll ── a new page starts at the top; Back returns to where the person was, once
// the page is tall enough again.
const SCROLL_KEY = 'edge.scroll'
const RESTORE_MS = 5000

function savedPositions() {
  try {
    return JSON.parse(sessionStorage.getItem(SCROLL_KEY) || '{}')
  } catch {
    return {}
  }
}

function restoreScroll(y) {
  const until = Date.now() + RESTORE_MS
  let frame
  const stop = () => {
    cancelAnimationFrame(frame)
    for (const e of ['wheel', 'touchstart', 'keydown', 'mousedown']) window.removeEventListener(e, stop)
  }
  const step = () => {
    window.scrollTo(0, y)
    if (Math.abs(window.scrollY - y) < 2 || Date.now() > until) stop()
    else frame = requestAnimationFrame(step)
  }
  for (const e of ['wheel', 'touchstart', 'keydown', 'mousedown']) window.addEventListener(e, stop, { passive: true })
  step()
  return stop
}

function usePageScroll({ location, type }) {
  const positions = useRef(null)
  const last = useRef(null)
  if (!positions.current) positions.current = savedPositions()

  useEffect(() => {
    window.history.scrollRestoration = 'manual'
    const save = () => {
      try {
        sessionStorage.setItem(SCROLL_KEY, JSON.stringify(positions.current))
      } catch {
        /* storage blocked: Back after a reload then starts at the top */
      }
    }
    window.addEventListener('pagehide', save)
    return () => window.removeEventListener('pagehide', save)
  }, [])

  useLayoutEffect(() => {
    const at = positions.current[location.key]
    const samePage = last.current === location.pathname
    last.current = location.pathname
    let stop
    if (type === 'POP' && at != null && !location.hash) stop = restoreScroll(at)
    else if (!samePage) window.scrollTo(0, 0)
    const keep = () => {
      positions.current[location.key] = window.scrollY
    }
    window.addEventListener('scroll', keep, { passive: true })
    return () => {
      stop?.()
      window.removeEventListener('scroll', keep)
    }
  }, [location.key, location.pathname, location.hash, type])
}
