import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'

import { signOut } from '../lib/api'
import { useBackend, useOnline, useSession } from '../lib/backend'
import { useOpening } from '../lib/opening'
import { useCover } from '../lib/waits'
import Bell from './Bell'
import Loading from './Loading'
import { useMenu } from './Menu'
import PageFailure, { PageBoundary } from './PageFailure'
import { StateBlock, TryAgain } from './States'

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
  const { open, box, button, toggle, close } = useMenu()
  const navigate = useNavigate()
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
      <button ref={button} type="button" aria-label={`Account: ${name}`} aria-expanded={open} onClick={toggle}>
        <span className="initials" aria-hidden="true">
          {initials(name)}
        </span>
        <span className="accn">{name}</span>
      </button>
      {open && (
        <div className="acc-menu">
          <button
            type="button"
            onClick={() => {
              signOut()
              close()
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
  const { signedIn } = useSession()
  const { line } = useCover()
  return (
    <>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="top pad">
        <Link to="/runs" className="logo" aria-label="edge home">
          <img src="/brand/edge-logo-light.svg" alt="edge" />
        </Link>
        <nav className="nav" aria-label="Main">
          <NavLink to="/runs">Prospects</NavLink>
          <NavLink to="/new">New analysis</NavLink>
          <NavLink to="/audit">Audit log</NavLink>
        </nav>
        {signedIn && <Bell />}
        <Account />
      </header>
      <div className="line-at" role="status">
        {line && (
          <div className="line">
            <span className="sr-only">Loading</span>
          </div>
        )}
      </div>
    </>
  )
}

const OFFLINE = { kind: 'network', offline: true }

// Every page but sign in: the header, then the page once the server answers. While it
// wakes, the waiting; after 3 minutes, "edge isn't answering", still trying.
export default function Shell() {
  const { state, retry } = useBackend()
  const { forget } = useOpening()
  const online = useOnline()
  const { pathname } = useLocation()
  if (state !== 'ready') {
    return (
      <>
        <Header />
        {online && state !== 'unreachable' ? (
          <main id="main">
            <Loading process="wake" />
          </main>
        ) : online ? (
          <main id="main" className="pad state-page">
            <StateBlock mark="notConfirmed" title={'{edge} isn\u2019t answering'} text="It may be restarting. This page tries again on its own." action={<TryAgain onClick={retry} />} />
          </main>
        ) : (
          <main id="main">
            <PageFailure error={OFFLINE} onRetry={retry} />
          </main>
        )}
      </>
    )
  }
  return (
    <>
      <Header />
      <PageBoundary key={pathname} onRetry={forget}>
        <div className="page-in">
          <Outlet />
        </div>
      </PageBoundary>
    </>
  )
}
