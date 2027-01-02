import { ChevronDown, Copy, ExternalLink, Info, Mail } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { safeUrl, siteName } from '../lib/format'
import { mailto } from '../lib/mailto'
import Edge from './Edge'
import SidePanel from './SidePanel'
import { ErrorState } from './States'
import { Late } from './Wait'

// The email drafts of one analysis and where to send them (design: 05e, 05f, 05g). edge
// never sends an email: a person copies a draft or opens it in their own email app. The
// panel opens at once and says inside it when the drafts are still loading.

// The roles that have drafts, from the saved answer.
export const draftRoles = (data) => (data?.decision_makers || []).filter((d) => d.emails?.length)

// Why there are none.
export const noDrafts = (data) => (data?.status === 'not_generated' ? 'The drafts didn\u2019t pass every check, so they aren\u2019t shown.' : 'None were saved with this analysis.')

const COPIED_MS = 1800
const TYPES = { intro: 'Introduction', follow_up: 'Follow-up', soft_close: 'Closing note' }

function CopyButton({ text, label, className = '' }) {
  const [state, setState] = useState('ready') // 'ready' | 'copied' | 'blocked'
  useEffect(() => {
    if (state !== 'copied') return undefined
    const t = setTimeout(() => setState('ready'), COPIED_MS)
    return () => clearTimeout(t)
  }, [state])
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setState('copied')
    } catch {
      setState('blocked')
    }
  }
  return (
    <>
      <button type="button" className={`btn btn-sm mail-b ${className}`} onClick={copy}>
        <Copy size={17} />
        <span aria-live="polite">{state === 'copied' ? 'Copied' : label}</span>
      </button>
      {state === 'blocked' && (
        <p className="mail-note" role="alert">
          Your browser blocked copying. Select the text and copy it yourself.
        </p>
      )}
    </>
  )
}

function SendTo({ contacts }) {
  const { status, email, email_source: source, contact_url: page } = contacts || {}
  const from = safeUrl(source?.url)
  const url = safeUrl(page)
  if (email) {
    return (
      <div className="mail-to">
        <div>
          <p className="mail-k">Send to</p>
          <p className="mail-a wrap-any">{email}</p>
          {from && (
            <p className="mail-k">
              Found on{' '}
              <a href={from} target="_blank" rel="noopener noreferrer nofollow">
                {siteName(from)}
              </a>
            </p>
          )}
        </div>
        <CopyButton text={email} label="Copy address" />
      </div>
    )
  }
  if (url) {
    return (
      <div className="mail-to">
        <div>
          <p className="mail-a">Contact page</p>
          <p className="mail-k wrap-any">{url.replace(/^https?:\/\//, '')}</p>
          <p className="mail-k">No email address found. Copy a draft and paste it into their form.</p>
        </div>
        <a href={url} target="_blank" rel="noopener noreferrer nofollow" className="btn btn-sm mail-b">
          <ExternalLink size={17} />
          Open contact page
        </a>
      </div>
    )
  }
  const title = { not_found: 'No public contact details found', not_checked: 'Contact details couldn\u2019t be checked' }[status] || 'Contact details weren\u2019t recorded'
  return (
    <div className="mail-to mail-none">
      <Info size={20} />
      <div>
        <p className="mail-a">{title}</p>
        <p className="mail-k">The drafts are ready to copy once you have the right person&rsquo;s address.</p>
      </div>
    </div>
  )
}

function Draft({ id, email, address, open, onToggle }) {
  const link = address && mailto(address, email.subject, email.body)
  return (
    <li className="mail">
      <h3>
        <button type="button" className="mail-h" aria-expanded={open} aria-controls={id} onClick={onToggle}>
          <span>
            <span className="mail-k">{TYPES[email.email_type] || 'Email'}</span>
            <span className="mail-s wrap-any">{email.subject}</span>
          </span>
          <ChevronDown size={18} className={open ? 'up' : undefined} />
        </button>
      </h3>
      {open && (
        <div className="mail-t" id={id}>
          <p className="wrap-any">{email.body}</p>
          <div className="mail-btns">
            <CopyButton text={`${email.subject}\n\n${email.body}`} label="Copy email" className="btn-dark" />
            {link && (
              <a href={link.href} className="btn btn-sm mail-b">
                <Mail size={17} />
                Open in email app
              </a>
            )}
          </div>
          {link?.short && <p className="mail-note">This email is too long to open with its text. Copy it, then paste it in.</p>}
        </div>
      )}
    </li>
  )
}

function Roles({ roles, at, onPick }) {
  const tabs = useRef([])
  const move = (e) => {
    const to = { ArrowRight: at + 1, ArrowLeft: at - 1, Home: 0, End: roles.length - 1 }[e.key]
    if (to == null) return
    e.preventDefault()
    const i = (to + roles.length) % roles.length
    onPick(i)
    tabs.current[i]?.focus()
  }
  return (
    <div className="roles" role="tablist" aria-label="Role">
      {roles.map((r, i) => (
        <button
          key={i}
          ref={(el) => {
            tabs.current[i] = el
          }}
          type="button"
          role="tab"
          id={`role-${i}`}
          aria-selected={i === at}
          aria-controls="role-panel"
          tabIndex={i === at ? 0 : -1}
          onClick={() => onPick(i)}
          onKeyDown={move}
        >
          {r.role_title}
        </button>
      ))}
    </div>
  )
}

// `outreach`: what useApi gives for /outreach.
export default function EmailDrafts({ open, onClose, org, outreach }) {
  const { data, error, reload } = outreach
  const roles = draftRoles(data)
  const contacts = data?.contacts
  const [at, setAt] = useState(0)
  const [shown, setShown] = useState(0) // the one open email, or null
  const role = roles[at]
  return (
    <SidePanel
      open={open}
      onClose={onClose}
      className="mails"
      title={`Email drafts for ${org}`}
      subtitle={
        <>
          <Edge /> never sends these. Read each one before you use it.
        </>
      }
      top={
        role && (
          <Roles
            roles={roles}
            at={at}
            onPick={(i) => {
              setAt(i)
              setShown(0)
            }}
          />
        )
      }
    >
      {role ? (
        <div role="tabpanel" id="role-panel" aria-labelledby={`role-${at}`}>
          {role.role_rationale && <p className="mails-why wrap-any">{role.role_rationale}</p>}
          <SendTo contacts={contacts} />
          <ul className="maill">
            {role.emails.map((e, i) => (
              <Draft key={`${at}-${i}`} id={`mail-${at}-${i}`} email={e} address={contacts?.email} open={shown === i} onToggle={() => setShown(shown === i ? null : i)} />
            ))}
          </ul>
        </div>
      ) : data || error?.status === 404 ? (
        <p className="muted">{noDrafts(data)}</p>
      ) : error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : (
        <Late on label="Loading the email drafts" />
      )}
    </SidePanel>
  )
}
