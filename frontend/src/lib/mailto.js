// A link that opens the person's own email app with a draft in it. Email apps want each
// line break as %0D%0A, and cut or refuse very long links: a long draft opens with the
// address and the subject only (`short`), and is copied instead.
export const MAX_LINK = 1800

export function mailto(address, subject, body) {
  const to = `mailto:${encodeURIComponent(address).replace(/%40/g, '@')}?subject=${encodeURIComponent(subject || '')}`
  const full = `${to}&body=${encodeURIComponent(String(body || '').replace(/\r\n|\r|\n/g, '\r\n'))}`
  return full.length > MAX_LINK ? { href: to, short: true } : { href: full, short: false }
}
