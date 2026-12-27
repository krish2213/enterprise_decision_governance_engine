import { useCallback, useEffect, useRef, useState } from 'react'

import { api } from './api'

// GET a path once (and again on reload()). Aborts on unmount or path change.
export function useApi(path, { skip = false } = {}) {
  const [state, setState] = useState({ data: null, error: null, loading: !skip })
  const [n, setN] = useState(0)
  useEffect(() => {
    if (skip || !path) return undefined
    const ctrl = new AbortController()
    setState((s) => ({ ...s, loading: true, error: null }))
    api(path, { signal: ctrl.signal })
      .then((data) => setState({ data, error: null, loading: false }))
      .catch((error) => {
        if (error?.name !== 'AbortError') setState({ data: null, error, loading: false })
      })
    return () => ctrl.abort()
  }, [path, skip, n])
  const reload = useCallback(() => setN((x) => x + 1), [])
  return { ...state, reload }
}

// Polls `fn` every `ms` while `active`, paused while the tab is hidden; cleans up.
export function usePoll(fn, ms, active) {
  const saved = useRef(fn)
  useEffect(() => {
    saved.current = fn
  }, [fn])
  useEffect(() => {
    if (!active) return undefined
    let timer
    let stopped = false
    const run = async () => {
      if (stopped) return
      if (document.visibilityState === 'visible') {
        try {
          await saved.current()
        } catch {
          /* the caller shows its own error state */
        }
      }
      if (!stopped) timer = setTimeout(run, ms)
    }
    const onVisible = () => {
      if (document.visibilityState === 'visible') {
        clearTimeout(timer)
        run()
      }
    }
    timer = setTimeout(run, ms)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      stopped = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [ms, active])
}
