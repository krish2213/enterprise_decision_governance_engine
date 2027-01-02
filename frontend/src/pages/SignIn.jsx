import { Eye, EyeOff } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'

import Edge from '../components/Edge'
import EdgeMark from '../components/EdgeMark'
import { BusyButton } from '../components/Wait'
import { signIn, verifyCode } from '../lib/api'
import { useBackend } from '../lib/backend'
import { friendlyMessage } from '../lib/errorWords'
import { useWait } from '../lib/waits'

// Whether any analysis was made public: the link to them shows only then.
function useSamples(ready) {
  const [has, setHas] = useState(false)
  useEffect(() => {
    if (!ready) return undefined
    const ctrl = new AbortController()
    fetch('/api/runs?limit=1', { headers: { Accept: 'application/json' }, signal: ctrl.signal })
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setHas(Boolean(d?.runs?.length)))
      .catch(() => {})
    return () => ctrl.abort()
  }, [ready])
  return has
}

export default function SignIn() {
  const { ready, state } = useBackend()
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const [show, setShow] = useState(false)
  const navigate = useNavigate()
  const location = useLocation()
  const samples = useSamples(ready)
  const next = location.state?.from || '/runs'
  useWait(busy, { process: ready ? 'signin' : 'wake', line: false })

  async function submit(e) {
    e.preventDefault()
    if (busy) return
    setShow(false) // the code is hidden again whatever happens next
    const n = name.trim()
    if (!n) return setError({ field: 'name', text: 'Enter your name.' })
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

  return (
    <main style={{ position: 'relative', minHeight: '100vh', overflow: 'hidden' }}>
      <div className="acut" aria-hidden="true" />
      {/* The two halves of the edge mark, as decoration only. */}
      <EdgeMark box="104 48 364 415" className="sign-halves" dark right={{ className: 'bh' }} />
      <div className="ag">
        <form onSubmit={submit} noValidate style={{ width: '100%', maxWidth: 400 }}>
          <img src="/brand/edge-logo-light.svg" alt="edge" style={{ display: 'block', height: 44, width: 'auto' }} />
          <h1 style={{ margin: '44px 0 0', fontSize: 44, lineHeight: 1.05, letterSpacing: '-0.04em', fontWeight: 600 }}>
            Sign in to <Edge />
          </h1>
          <p className="body sign-mb">Know before you pitch.</p>
          <div style={{ height: 30 }} />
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
            aria-describedby={error?.field === 'name' ? 'sign-err' : undefined}
          />
          <label className="label" htmlFor="uc" style={{ marginTop: 20 }}>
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
              aria-describedby={error && error.field !== 'name' ? 'sign-err' : undefined}
            />
            <button
              type="button"
              className="pw-toggle"
              aria-controls="uc"
              aria-label={show ? 'Hide access code' : 'Show access code'}
              title={show ? 'Hide access code' : 'Show access code'}
              onClick={() => setShow((v) => !v)}
            >
              {/* As in the design: the struck-through eye while the code is hidden. */}
              {show ? <Eye size={22} /> : <EyeOff size={22} />}
            </button>
          </div>
          {error && (
            <p id="sign-err" className="error-text" role="alert">
              {error.text}
            </p>
          )}
          <div style={{ marginTop: 26, display: 'flex', alignItems: 'center', gap: 20, flexWrap: 'wrap' }}>
            <BusyButton type="submit" className="btn btn-dark" style={{ minHeight: 52 }} busy={busy}>
              Sign in
            </BusyButton>
            {samples && <Link to="/runs">View sample analyses</Link>}
          </div>
          {!ready && state !== 'unreachable' && (
            <p className="hint" style={{ marginTop: 18 }}>
              Getting <Edge /> ready. You can fill this in meanwhile.
            </p>
          )}
          {state === 'unreachable' && (
            <p className="error-text" style={{ marginTop: 18 }}>
              <span>
                <Edge /> isn&rsquo;t answering. It may be restarting.
              </span>
            </p>
          )}
        </form>
        <div className="ar">
          <p className="ar-head">Know before you pitch</p>
          <p className="ar-sub">{'See which companies are worth your team\u2019s time.'}</p>
        </div>
      </div>
    </main>
  )
}
