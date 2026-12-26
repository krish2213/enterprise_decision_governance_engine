// One door to the backend. Paths are relative (/api/...): the Vite proxy in development,
// a Vercel rewrite in production. The access code lives only in this tab's session
// storage and is sent as a header; it is never put in a URL or logged.

const CODE_KEY = 'edge.access'

export function accessCode() {
  try {
    return sessionStorage.getItem(CODE_KEY) || ''
  } catch {
    return ''
  }
}

export function setAccessCode(code) {
  try {
    if (code) sessionStorage.setItem(CODE_KEY, code)
    else sessionStorage.removeItem(CODE_KEY)
  } catch {
    /* storage blocked: the code then lasts only for this page */
  }
  window.dispatchEvent(new Event('edge-access'))
}

export class ApiError extends Error {
  constructor(status, message, body) {
    super(message)
    this.status = status
    this.body = body
    this.kind = errorKind(status, body)
  }
}

// The next midnight in America/Los_Angeles (when EDGE's daily counts reset), shown in
// the viewer's own time zone, e.g. "13:30".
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
  const reset = new Date(now.getTime() + msToMidnight)
  return reset.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
}

function errorKind(status, body) {
  const text = String(body?.error || '')
  if (status === 0) return 'unreachable'
  if (status === 429 && /run cap/i.test(text)) return 'run_cap'
  if (status === 429 && /access code/i.test(text)) return 'code_limit'
  if (status === 429) return 'quota'
  if (status === 401) return 'needs_code'
  if (status === 503 && /no access code configured/i.test(text)) return 'read_only_server'
  if (status === 502 || status === 503 || status === 504) return 'unreachable'
  if (status === 404) return 'not_found'
  if (status === 409) return 'conflict'
  return 'error'
}

// Plain messages for the limits and refusals a visitor can meet; raw server text is
// shown only for the rest, where it is already written for people.
export function friendlyMessage(err) {
  switch (err?.kind) {
    case 'run_cap':
      return `Today's analysis limit is used up. It resets at ${resetTimeLocal()} your time.`
    case 'quota':
      return `The analysis engine's daily model quota is nearly used up. It resets at ${resetTimeLocal()} your time.`
    case 'code_limit':
      return 'Too many wrong access codes from this network. Wait a few minutes and try again.'
    case 'needs_code':
      return 'This needs the access code.'
    case 'read_only_server':
      return 'Changes are switched off on this server: it runs read-only.'
    case 'unreachable':
      return 'The analysis engine is not answering. It may be starting up; try again in a moment.'
    case 'not_found':
      return 'Not found.'
    default:
      return err?.message || 'Something went wrong.'
  }
}

export async function api(path, { method = 'GET', body, signal, form } = {}) {
  const headers = { Accept: 'application/json' }
  const code = accessCode()
  if (code) headers['X-Edge-Access'] = code
  let payload
  if (form) payload = form
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  let res
  try {
    res = await fetch(path, { method, headers, body: payload, signal })
  } catch (e) {
    if (e?.name === 'AbortError') throw e
    throw new ApiError(0, 'Network error', null)
  }
  let data = null
  try {
    data = await res.json()
  } catch {
    data = null
  }
  if (!res.ok) throw new ApiError(res.status, data?.error || `HTTP ${res.status}`, data)
  return data
}
