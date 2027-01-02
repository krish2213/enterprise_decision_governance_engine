import { useCallback, useEffect, useRef, useState } from 'react'

import { api } from './api'
import { ANSWER_MS } from './waits'

const join = (base, offset, limit) => `${base}${base.includes('?') ? '&' : '?'}offset=${offset}&limit=${limit}`

// A list the server pages (offset, limit, next_offset). Keeps every loaded page in
// `bodies`; more() appends the next one. `first` is how many to load at the start (to
// restore a longer list after Back). Answers for an older `base` are dropped. The old pages
// stay on show until the new ones are there; `of` is the `base` they belong to.
export function usePaged(base, { first = 20, step = 20, skip = false } = {}) {
  const [state, setState] = useState({ bodies: [], of: null, error: null, loading: !skip, loadingMore: false, moreError: null })
  const [n, setN] = useState(0)
  const gen = useRef(0)
  const firstRef = useRef(first)
  firstRef.current = first

  useEffect(() => {
    if (skip || !base) return undefined
    const mine = ++gen.current
    const ctrl = new AbortController()
    setState((s) => ({ ...s, error: null, loading: true, loadingMore: false, moreError: null }))
    api(join(base, 0, firstRef.current), { signal: ctrl.signal, timeout: ANSWER_MS })
      .then((body) => {
        if (mine === gen.current) setState((s) => ({ ...s, bodies: [body], of: base, loading: false }))
      })
      .catch((error) => {
        if (error?.name !== 'AbortError' && mine === gen.current) setState((s) => ({ ...s, error, loading: false }))
      })
    return () => ctrl.abort()
  }, [base, skip, n])

  const last = state.bodies[state.bodies.length - 1]
  const next = last?.next_offset ?? null
  const busy = state.loadingMore
  const more = useCallback(async () => {
    if (next == null || busy) return
    const mine = gen.current
    setState((s) => ({ ...s, loadingMore: true, moreError: null }))
    try {
      const body = await api(join(base, next, step), { timeout: ANSWER_MS })
      if (mine === gen.current) setState((s) => ({ ...s, bodies: [...s.bodies, body], loadingMore: false }))
    } catch (moreError) {
      if (mine === gen.current) setState((s) => ({ ...s, moreError, loadingMore: false }))
    }
  }, [base, next, step, busy])

  const reload = useCallback(() => setN((x) => x + 1), [])
  return { ...state, head: state.bodies[0] || null, hasMore: next != null, more, reload }
}
