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
  if (status === 502 || status === 503 || status === 504) return 'unreachable'
  if (status === 404) return 'not_found'
  if (status === 409) return 'conflict'
  if (status === 400 && /no readable text/i.test(text)) return 'no_text'
  return 'error'
}

// Plain words for the refusals a person can meet. Server text is shown only where it is
// already written for people; never with the access code in it (it never is).
export function friendlyMessage(err) {
  switch (err?.kind) {
    case 'run_cap':
      return `Today's free limit is used up. New runs open again at ${resetTimeLocal()}. Past results still work.`
    case 'quota':
      return `Today's free model quota is nearly used up. New runs open again at ${resetTimeLocal()}. Past results still work.`
    case 'code_limit':
      return err.retryAt
        ? `Sign-in is paused for a short while on this network. You can try again at ${retryTimeLocal(err.retryAt)}.`
        : 'Sign-in is paused for a short while on this network. Try again in a few minutes.'
    case 'needs_code':
      return 'That access code was not accepted.'
    case 'read_only_server':
      return 'Changes are switched off on this server: it runs read-only.'
    case 'uploads_off':
      return 'Uploads are switched off on this server.'
    case 'unreachable':
      return 'The server is not answering. It may be starting up or restarting.'
    case 'network':
      return 'The connection was lost. Check your network, then try again.'
    case 'not_found':
      return 'This run does not exist, or it is private.'
    case 'active_run':
      return 'Another analysis is running. Edge runs one at a time.'
    case 'files_gone':
      return 'The server no longer has the files for this analysis. Add them again, then start.'
    case 'no_text':
      return 'This file has no readable text. It may be a scanned image. Upload a PDF with selectable text, or a text file.'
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

// Checks a code with the server before keeping it (wrong codes count against the IP).
export async function verifyCode(code) {
  let res
  try {
    res = await fetch('/api/access/verify', {
      method: 'POST',
      headers: { Accept: 'application/json', 'X-Edge-Access': code },
    })
  } catch {
    throw new ApiError(0, 'Network error', null)
  }
  let data = null
  try {
    data = await res.json()
  } catch {
    data = null
  }
  if (!res.ok) throw new ApiError(res.status, data?.error || `HTTP ${res.status}`, data)
  return true
}
