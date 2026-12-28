import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom'

import { signOut } from '../lib/api'
import { useBackend, useSession } from '../lib/backend'
import Loading from './Loading'
import { ActionButton, StateBlock } from './States'

export function initials(name) {
  const parts = String(name || '')
    .trim()
    .split(/\s+/)
    .filter(Boolean)
  if (!parts.length) return ''
  const first = parts[0][0] || ''
  const last = parts.length > 1 ? parts[parts.length - 1][0] : ''
  return (first + last).toUpperCase()
}

function Account() {
  const { name, signedIn } = useSession()
  const [open, setOpen] = useState(false)
  const box = useRef(null)
  const navigate = useNavigate()
  useEffect(() => {
    if (!open) return undefined
    const close = (e) => {
      if (e.key === 'Escape' || (e.type === 'mousedown' && !box.current?.contains(e.target))) setOpen(false)
    }
    document.addEventListener('keydown', close)
    document.addEventListener('mousedown', close)
    return () => {
      document.removeEventListener('keydown', close)
      document.removeEventListener('mousedown', close)
    }
  }, [open])
  if (!signedIn) {
    return (
      <p className="acc">
        <Link to="/signin" className="btn btn-sm">
          Sign in
        </Link>
      </p>
    )
  }
  return (
    <div className="acc" ref={box}>
      <button type="button" aria-expanded={open} aria-haspopup="true" onClick={() => setOpen((o) => !o)}>
        <span className="initials" aria-hidden="true">
          {initials(name)}
        </span>
        {name}
      </button>
      {open && (
        <div className="acc-menu">
          <button
            type="button"
            onClick={() => {
              signOut()
              setOpen(false)
              navigate('/signin')
            }}
          >
            Sign out
          </button>
        </div>
      )}
    </div>
  )
}

export function Header() {
  return (
    <header className="top pad">
      <Link to="/runs" className="logo" aria-label="edge home">
        <img src="/brand/edge-logo-light.svg" alt="edge" />
      </Link>
      <nav className="nav" aria-label="Main">
        <NavLink to="/runs">Runs</NavLink>
        <NavLink to="/new">New analysis</NavLink>
        <NavLink to="/audit">Audit log</NavLink>
      </nav>
      <Account />
    </header>
  )
}

// Every page but sign in: the header, then the page once the server answers. While it
// wakes, the loading screen; after 3 minutes, "The server isn't answering".
export default function Shell() {
  const { state, elapsed, retry } = useBackend()
  if (state !== 'ready') {
    if (state === 'unreachable') {
      return (
        <>
          <a className="skip" href="#main">
            Skip to content
          </a>
          <Header />
          <main id="main" className="pad state-page">
            <StateBlock
              mark="notProven"
              title={'The server isn\u2019t answering'}
              text={`It has been ${Math.max(3, Math.round(elapsed / 60))} minutes. It may be restarting.`}
              action={
                <ActionButton icon="replace" onClick={retry}>
                  Try again
                </ActionButton>
              }
            />
          </main>
        </>
      )
    }
    return <Loading process="wake" elapsed={elapsed} />
  }
  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <Header />
      <Outlet />
    </>
  )
}
