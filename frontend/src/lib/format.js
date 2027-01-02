// Small helpers shared by the screens. Pure: no API calls, no invented values.

// The five outcomes, in board order (decision 0012), as the backend stores them.
export const OUTCOMES = ['Do Not Pursue', 'Insufficient Evidence', 'Qualify Further', 'Monitor', 'Pursue']

// "Qualify Further" -> "Qualify further" (sentence case in the interface).
export function sentence(text) {
  const s = String(text || '')
  return s ? s[0].toUpperCase() + s.slice(1).toLowerCase() : ''
}

// "Jollibee’s", "FlameX Foods’"
export const possessive = (name) => `${name}\u2019${/s$/i.test(String(name).trim()) ? '' : 's'}`

export function plural(n, one, many = `${one}s`) {
  return n === 1 ? one : many
}

function toDate(iso) {
  if (!iso) return null
  const d = new Date(iso)
  return Number.isNaN(d.getTime()) ? null : d
}

// "26 Dec, 22:01" in the viewer's time zone.
export function shortDate(iso) {
  const d = toDate(iso)
  if (!d) return ''
  const day = d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' })
  const time = d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })
  return `${day}, ${time}`
}

// "30 Dec"
export function dayMonth(iso) {
  const d = toDate(iso)
  return d ? d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short' }) : ''
}

// "30 Dec 2026, 11:20"
export function fullDate(iso) {
  const d = toDate(iso)
  return d ? `${dayMonth(iso)} ${d.getFullYear()}, ${d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit' })}` : ''
}

// "27 December 2026"
export function longDate(iso) {
  const d = toDate(iso)
  return d ? d.toLocaleDateString('en-GB', { day: 'numeric', month: 'long', year: 'numeric' }) : ''
}

// "21:58:12"
export function clock(iso) {
  const d = toDate(iso)
  return d ? d.toLocaleTimeString('en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : ''
}

// 95 -> "1:35"
export function minutesSeconds(seconds) {
  if (seconds == null || Number.isNaN(seconds)) return ''
  const s = Math.max(0, Math.round(seconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

// Only http and https links are ever rendered.
export function safeUrl(url) {
  try {
    const u = new URL(String(url || ''))
    return u.protocol === 'http:' || u.protocol === 'https:' ? u.href : null
  } catch {
    return null
  }
}

// "www.qsrmagazine.com" -> "qsrmagazine.com"
export function siteName(url) {
  try {
    return new URL(String(url || '')).hostname.replace(/^www\./, '')
  } catch {
    return ''
  }
}

export function percent(strength) {
  return strength && strength.percent != null ? `${strength.percent}%` : ''
}
