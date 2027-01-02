import { useCallback, useEffect, useRef, useState } from 'react'

import { api } from './api'
import { PAGE_MS, useLoaded } from './opening'

// GET a path once (and again on reload()). Aborts on unmount or path change. What was
// already loaded while the page was opening is used, not requested twice.
export function useApi(path, { skip = false } = {}) {
  const given = useLoaded(skip ? null : path)
  const [first] = useState(given ? path : null)
  const [state, setState] = useState(given ? { data: null, error: null, ...given, loading: false } : { data: null, error: null, loading: !skip })
  const [n, setN] = useState(0)
  useEffect(() => {
    if (skip || !path || (n === 0 && path === first)) return undefined
    const ctrl = new AbortController()
    setState((s) => ({ ...s, loading: true, error: null }))
    api(path, { signal: ctrl.signal, timeout: PAGE_MS })
      .then((data) => setState({ data, error: null, loading: false }))
      .catch((error) => {
        if (error?.name !== 'AbortError') setState({ data: null, error, loading: false })
      })
    return () => ctrl.abort()
  }, [path, skip, n, first])
  const reload = useCallback(() => setN((x) => x + 1), [])
  return { ...state, reload }
}

// Calls `fn` every `ms` while `active`; paused while the tab is hidden, and at once when the
// tab is shown or the browser is online again.
export function usePoll(fn, ms, active) {
  const saved = useRef(fn)
  useEffect(() => {
    saved.current = fn
  }, [fn])
  useEffect(() => {
    if (!active) return undefined
    let timer
    let turn = 0 // only the newest round sets the next timer
    const run = async () => {
      clearTimeout(timer)
      const mine = ++turn
      if (document.visibilityState === 'visible') await saved.current()
      if (mine === turn) timer = setTimeout(run, ms)
    }
    const now = () => {
      if (document.visibilityState === 'visible') run()
    }
    timer = setTimeout(run, ms)
    document.addEventListener('visibilitychange', now)
    window.addEventListener('online', now)
    return () => {
      turn = -1
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', now)
      window.removeEventListener('online', now)
    }
  }, [ms, active])
}
