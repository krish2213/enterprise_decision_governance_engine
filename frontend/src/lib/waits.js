import { useEffect, useLayoutEffect, useState, useSyncExternalStore } from 'react'

// Every wait in edge, in one place (owner, 2027-01-02, decision 0023).
//
// A small action (search, a panel, a list, a file) shows movement only where it waits, and
// only after LATE_MS: useLate. An action that leads to another page or state is one wait,
// however many steps it has: useWait. Its loading screen fades in only after COVER_MS, then
// stays at least COVER_STAY_MS and fades out into the page that is ready under it.

export const LATE_MS = 300
export const COVER_MS = 2000
export const COVER_STAY_MS = 3000
export const FADE_MS = 250 // as in index.css (.ld-screen)
const GAP_MS = 150 // the next step of one action begins within this
const READING_MS = 400 // movement that replaces something stays this long, so it can't blink
export const ANSWER_MS = 30_000 // no answer by then counts as no answer

const IDLE = { words: null, phase: null, wake: false, line: false }
const going = new Map()
const listeners = new Set()
let view = IDLE
let nextId = 0
let started = null // the words of the step that began this wait
let shownAt = 0
let coverTimer = null
let restTimer = null

function set(changes) {
  view = { ...view, ...changes }
  listeners.forEach((tell) => tell())
}

function cover() {
  coverTimer = null
  shownAt = performance.now()
  set({ words: started, phase: 'in' })
}

function rest() {
  clearTimeout(coverTimer)
  coverTimer = null
  set({ line: false })
  if (view.phase !== 'in') return
  const left = shownAt + COVER_STAY_MS - performance.now()
  restTimer = setTimeout(
    () => {
      set({ phase: 'out' })
      restTimer = setTimeout(() => set(IDLE), FADE_MS)
    },
    Math.max(0, left),
  )
}

const waking = () => [...going.values()].some((w) => w.process === 'wake')

function begin(words) {
  const id = ++nextId
  going.set(id, words)
  const fading = view.phase === 'out'
  clearTimeout(restTimer)
  if (fading) set(IDLE)
  if (view.phase !== 'in' && !coverTimer) {
    started = words
    coverTimer = setTimeout(cover, COVER_MS)
  }
  set({ wake: waking(), line: view.line || words.line !== false })
  return id
}

function end(id) {
  going.delete(id)
  if (going.size) {
    set({ wake: waking() })
    return
  }
  clearTimeout(restTimer)
  restTimer = setTimeout(rest, GAP_MS)
}

const subscribe = (tell) => {
  listeners.add(tell)
  return () => listeners.delete(tell)
}
export const useCover = () => useSyncExternalStore(subscribe, () => view)

// One step of an action that leads to another page or state, while `on`. `words`: {process,
// title, sub, run} for the loading screen, and `line: false` when a pressed button shows the
// waiting instead of the thin line.
export function useWait(on, { process, title, sub, run, line } = {}) {
  useLayoutEffect(() => {
    if (!on) return undefined
    const id = begin({ process, title, sub, run, line })
    return () => end(id)
  }, [on, process, title, sub, line]) // a newer `run` never changes what is on show
}

// Whether something has been going on for longer than LATE_MS. With `steady`, it then stays
// long enough to be seen.
export function useLate(on, steady = false) {
  const [late, setLate] = useState(false)
  const [since, setSince] = useState(0)
  useEffect(() => {
    if (on === late) return undefined
    const left = on ? LATE_MS : steady ? since + READING_MS - performance.now() : 0
    const t = setTimeout(
      () => {
        setLate(on)
        setSince(performance.now())
      },
      Math.max(0, left),
    )
    return () => clearTimeout(t)
  }, [on, late, steady, since])
  return steady ? late : on && late
}
