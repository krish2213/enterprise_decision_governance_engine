// One door to the backend. Paths are relative (/api/...): the Vite proxy in development,
// a Vercel rewrite in production. The access code and the person's name live only in
// this tab's session storage; the code is sent as a header and is never put in a URL,
// a log, an error message or a PDF.

const CODE_KEY = 'edge.access'
const NAME_KEY = 'edge.name'

function read(key) {
  try {
    return sessionStorage.getItem(key) || ''
  } catch {
    return ''
  }
}

function write(key, value) {
  try {
    if (value) sessionStorage.setItem(key, value)
    else sessionStorage.removeItem(key)
  } catch {
    /* storage blocked: the value then lasts only for this page */
  }
}

export function accessCode() {
  return read(CODE_KEY)
}

export function personName() {
  return read(NAME_KEY)
}

export function signIn(name, code) {
  write(NAME_KEY, name)
  write(CODE_KEY, code)
  window.dispatchEvent(new Event('edge-access'))
}

export function signOut() {
  write(NAME_KEY, '')
  write(CODE_KEY, '')
  window.dispatchEvent(new Event('edge-access'))
}

export class ApiError extends Error {
  constructor(status, message, body) {
    super(message)
    this.status = status
    this.body = body
    this.kind = errorKind(status, body)
    this.offline = status === 0 && navigator.onLine === false
    // When a paused sign-in opens again, fixed now so it does not drift on re-render.
    const wait = Number(body?.retry_after_seconds)
    this.retryAt = wait > 0 ? new Date(Date.now() + wait * 1000) : null
  }
}

// "14:32" in the viewer's time zone; a later day is named too.
export function retryTimeLocal(at, now = new Date()) {
  const time = at.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
  if (at.toDateString() === now.toDateString()) return time
  return `${at.toLocaleDateString([], { weekday: 'long' })} ${time}`
}

// The next midnight in America/Los_Angeles (when the daily counts reset), shown in the
// viewer's own time zone, for example "09:00".
export function resetTimeLocal(now = new Date()) {
  const la = new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/Los_Angeles',
    hour: 'numeric',
    minute: 'numeric',
    second: 'numeric',
    hourCycle: 'h23',
  }).formatToParts(now)
  const part = (t) => Number(la.find((p) => p.type === t)?.value || 0)
  const msToMidnight =
    ((23 - part('hour')) * 3600 + (59 - part('minute')) * 60 + (60 - part('second'))) * 1000
  return new Date(now.getTime() + msToMidnight).toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
  })
}

// Why an analysis failed, in the server's own sentence, with {time} filled in. When the
// server gives no time, the sentence that needs it is left out.
export function failureText(failure) {
  const text = failure?.text || ''
  if (!text.includes('{time}')) return text
  const at = new Date(failure.available_at || '')
  if (Number.isNaN(at.getTime())) return text.replace(/[^.]*\{time\}[^.]*\.?/, '').trim()
  return text.replace('{time}', retryTimeLocal(at))
}

function errorKind(status, body) {
  const text = String(body?.error || '')
  if (status === 0) return 'network'
  if (body?.code === 'files_gone') return 'files_gone'
  if (status === 409 && /already running/i.test(text)) return 'active_run'
  if (status === 429 && /run cap/i.test(text)) return 'run_cap'
  if (status === 429 && (body?.blocked || /access code/i.test(text))) return 'code_limit'
  if (status === 429) return 'quota'
  if (status === 401 || status === 403) return /disabled/i.test(text) ? 'uploads_off' : 'needs_code'
  if (status === 503 && /no access code configured/i.test(text)) return 'read_only_server'
  if (status === 503 && /zoho crm is not configured/i.test(text)) return 'no_zoho'
  if (status === 502 || status === 503 || status === 504) return 'unreachable'
  if (status === 404) return 'not_found'
  if (status === 409) return 'conflict'
  if (status === 400 && /no readable text/i.test(text)) return 'no_text'
  return 'error'
}

// Nothing came back, so what was asked for may or may not have been done.
export const noAnswer = (error) => error?.kind === 'network' || error?.kind === 'unreachable'

// A PDF the server sent: { blob, name }. Anything else, or an empty file, is an error.
async function pdfOf(res) {
  const name = decodeURIComponent(/filename\*=UTF-8''([^;]+)/i.exec(res.headers.get('Content-Disposition'))?.[1] || '')
  const plain = /filename="?([^";]+)"?/i.exec(res.headers.get('Content-Disposition'))?.[1]
  let blob = null
  try {
    blob = await res.blob()
  } catch {
    throw new ApiError(0, 'Network error', null)
  }
  if (!blob.size || blob.type !== 'application/pdf') throw new ApiError(res.status, 'Not a PDF', null)
  return { blob, name: name || plain || 'edge report.pdf' }
}

const SIGN_IN_MS = 90_000 // the first request may have to wake the server

// `timeout` (ms): no answer by then counts as no answer at all. `pdf`: the answer is a file.
// `code`: the access code to send instead of the one this tab keeps.
export async function api(path, { method = 'GET', body, signal, form, timeout, pdf, code = accessCode() } = {}) {
  const headers = { Accept: 'application/json' }
  if (code) headers['X-Edge-Access'] = code
  let payload
  if (form) payload = form
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  const ctrl = new AbortController()
  const stop = () => ctrl.abort()
  if (signal?.aborted) stop()
  signal?.addEventListener('abort', stop)
  const timer = timeout ? setTimeout(stop, timeout) : null
  let res
  try {
    res = await fetch(path, { method, headers, body: payload, signal: ctrl.signal })
  } catch (e) {
    if (signal?.aborted) throw e
    throw new ApiError(0, 'Network error', null)
  } finally {
    clearTimeout(timer)
  }
  if (pdf && res.ok) return pdfOf(res)
  let data = null
  try {
    data = await res.json()
  } catch {
    data = null
  }
  if (!res.ok) throw new ApiError(res.status, data?.error || `HTTP ${res.status}`, data)
  return data
}

// Checks a code with the server before keeping it (wrong codes count against the IP).
export const verifyCode = (code) => api('/api/access/verify', { method: 'POST', code, timeout: SIGN_IN_MS })
