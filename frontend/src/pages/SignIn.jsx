import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'

import { Icon } from '../components/Icon'
import Loading from '../components/Loading'
import { friendlyMessage, signIn, verifyCode } from '../lib/api'
import { useBackend } from '../lib/backend'

const POINTS = [
  ['search', 'Agents research the prospect'],
  ['checks', 'A second model checks every claim'],
  ['person', 'You make the decision'],
  ['arrow', 'The lead goes to your CRM'],
]

// Whether any run was made public: the link to sample runs shows only then.
function usePublicRuns(ready) {
  const [has, setHas] = useState(false)
  useEffect(() => {
    if (!ready) return undefined
    const ctrl = new AbortController()
    fetch('/api/runs', { headers: { Accept: 'application/json' }, signal: ctrl.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setHas(Boolean(d?.runs?.length)))
      .catch(() => {})
    return () => ctrl.abort()
  }, [ready])
  return has
}

export default function SignIn() {
  const { ready, state, elapsed } = useBackend()
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [show, setShow] = useState(false)
  const navigate = useNavigate()
  const location = useLocation()
  const samples = usePublicRuns(ready)
  const next = location.state?.from || '/runs'

  async function submit(e) {
    e.preventDefault()
    if (busy) return
    setShow(false) // the code is hidden again whatever happens next
    const n = name.trim()
    if (!n) return setError({ field: 'name', text: 'Enter your name. It appears beside your decisions.' })
    if (!code) return setError({ field: 'code', text: 'Enter the access code.' })
    setBusy(true)
    setError(null)
    try {
      await verifyCode(code)
      signIn(n.slice(0, 100), code)
      navigate(next, { replace: true })
    } catch (err) {
      // A paused sign-in says nothing about the code, so the field is not marked wrong.
      setError({ field: err?.kind === 'code_limit' ? null : 'code', text: friendlyMessage(err) })
      setBusy(false)
    }
  }

  if (busy && !ready) return <Loading process="wake" elapsed={elapsed} />
  if (busy) return <Loading process="signin" />

  return (
    <main style={{ position: 'relative', minHeight: '100vh', overflow: 'hidden' }}>
      <div className="acut" aria-hidden="true" />
      <div className="ag">
        <form onSubmit={submit} noValidate style={{ width: '100%', maxWidth: 400 }}>
          <img src="/brand/edge-logo-light.svg" alt="edge" style={{ display: 'block', height: 44, width: 'auto' }} />
          <h1 style={{ margin: '44px 0 0', fontSize: 44, lineHeight: 1.05, letterSpacing: '-0.04em', fontWeight: 600 }}>
            Sign in to edge
          </h1>
          <p className="body" style={{ margin: '10px 0 28px', fontSize: 17 }}>
            Start analyses, make decisions and send leads.
          </p>
          <label className="label" htmlFor="un">
            Your name
          </label>
          <input
            id="un"
            className="field"
            type="text"
            autoComplete="name"
            maxLength={100}
            value={name}
            onChange={(e) => setName(e.target.value)}
            aria-invalid={error?.field === 'name' || undefined}
            aria-describedby="un-hint"
          />
          <p id="un-hint" className="hint" style={{ marginBottom: 20 }}>
            Appears beside your decisions in the audit log
          </p>
          <label className="label" htmlFor="uc">
            Access code
          </label>
          <div className="pw">
            <input
              id="uc"
              className="field"
              type={show ? 'text' : 'password'}
              autoComplete="off"
              autoCapitalize="off"
              autoCorrect="off"
              spellCheck={false}
              value={code}
              onChange={(e) => setCode(e.target.value)}
              aria-invalid={error?.field === 'code' || undefined}
              aria-describedby={error ? 'sign-err' : undefined}
            />
            <button
              type="button"
              className="pw-toggle"
              aria-controls="uc"
              aria-label={show ? 'Hide access code' : 'Show access code'}
              title={show ? 'Hide access code' : 'Show access code'}
              onClick={() => setShow((v) => !v)}
            >
              <Icon name={show ? 'eyeOff' : 'eye'} size={22} />
            </button>
          </div>
          {error && (
            <p id="sign-err" className="error-text" role="alert">
              {error.text}
            </p>
          )}
          <div style={{ marginTop: 26, display: 'flex', alignItems: 'center', gap: 20, flexWrap: 'wrap' }}>
            <button type="submit" className="btn btn-dark" style={{ minHeight: 52 }}>
              Sign in
            </button>
            {samples && <Link to="/runs">View sample runs</Link>}
          </div>
          {!ready && state !== 'unreachable' && (
            <p className="hint" style={{ marginTop: 18 }}>
              Waking up the server. You can fill this in meanwhile.
            </p>
          )}
          {state === 'unreachable' && (
            <p className="error-text" style={{ marginTop: 18 }}>
              {'The server isn\u2019t answering. It may be restarting.'}
            </p>
          )}
        </form>
        <div className="ar" style={{ color: '#fff', position: 'relative' }}>
          <p style={{ fontSize: 56, lineHeight: 1.02, letterSpacing: '-0.045em', fontWeight: 600, textWrap: 'balance' }}>
            Know which prospects are worth it, and why
          </p>
          <ol style={{ listStyle: 'none', margin: '40px 0 0', padding: 0, fontSize: 19 }}>
            {POINTS.map(([icon, text], i) => (
              <li
                key={icon}
                className="as"
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 16,
                  padding: '14px 0',
                  borderTop: '1px solid #3A364A',
                  animationDelay: `${0.2 + i * 0.25}s`,
                }}
              >
                <Icon name={icon} size={24} stroke="#FF6A4D" />
                {text}
              </li>
            ))}
          </ol>
        </div>
      </div>
    </main>
  )
}
