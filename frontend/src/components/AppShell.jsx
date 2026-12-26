import { useEffect, useRef, useState } from 'react'
import { NavLink, Outlet } from 'react-router-dom'
import {
  faKey,
  faLock,
  faLockOpen,
  faMoon,
  faRotateRight,
  faServer,
  faSun,
  faXmark,
} from '@fortawesome/free-solid-svg-icons'

import { api, friendlyMessage, setAccessCode } from '../lib/api'
import { useAccess, useBackend, useTheme } from '../lib/backend'
import { cn } from '../lib/cn'
import { Button, Icon, Skeleton } from './ui'

const NAV = [
  { to: '/', label: 'Runs', end: true },
  { to: '/new', label: 'New analysis' },
  { to: '/audit', label: 'Audit log' },
]

export default function AppShell() {
  const { theme, toggle } = useTheme()
  return (
    <div className="flex min-h-screen flex-col">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:top-2 focus:left-2 focus:bg-surface focus:px-3 focus:py-2"
      >
        Skip to content
      </a>
      <header className="border-b border-rule bg-surface">
        <div className="mx-auto flex h-14 max-w-[1200px] items-center gap-6 px-6">
          <NavLink to="/" aria-label="EDGE home" className="shrink-0">
            <img
              src={theme === 'dark' ? '/brand/edge-logo-dark.svg' : '/brand/edge-logo-light.svg'}
              alt="EDGE"
              className="h-6 w-auto"
            />
          </NavLink>
          <nav aria-label="Main" className="hidden gap-1 sm:flex">
            {NAV.map((n) => (
              <NavLink
                key={n.to}
                to={n.to}
                end={n.end}
                className={({ isActive }) =>
                  cn(
                    'relative px-3 py-4 text-sm text-ink-2 hover:text-ink',
                    isActive &&
                      'font-medium text-ink after:absolute after:inset-x-3 after:-bottom-px after:h-0.5 after:bg-mark',
                  )
                }
              >
                {n.label}
              </NavLink>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-1">
            <BackendDot />
            <AccessControl />
            <Button
              variant="quiet"
              onClick={toggle}
              aria-label={theme === 'dark' ? 'Switch to light theme' : 'Switch to dark theme'}
            >
              <Icon icon={theme === 'dark' ? faSun : faMoon} />
            </Button>
          </div>
        </div>
        <nav aria-label="Main (mobile)" className="flex gap-1 border-t border-rule px-4 sm:hidden">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              end={n.end}
              className={({ isActive }) =>
                cn('px-3 py-2.5 text-sm text-ink-2', isActive && 'font-medium text-ink')
              }
            >
              {n.label}
            </NavLink>
          ))}
        </nav>
      </header>
      <BackendStrip />
      <main id="main" className="mx-auto w-full max-w-[1200px] flex-1 px-6 py-8 sm:py-10">
        <Outlet />
      </main>
      <footer className="border-t border-rule">
        <div className="mx-auto flex max-w-[1200px] flex-col gap-1 px-6 py-5 text-xs text-ink-3 sm:flex-row sm:justify-between">
          <span>
            EDGE decides outcomes by fixed rules over quoted evidence; a person approves every CRM
            push. A verified quote proves the text exists, not that it supports the claim.
          </span>
          <span>
            Icons:{' '}
            <a className="underline" href="https://fontawesome.com/license/free">
              Font Awesome Free
            </a>{' '}
            (CC BY 4.0)
          </span>
        </div>
      </footer>
    </div>
  )
}

function BackendDot() {
  const { state } = useBackend()
  const label = {
    checking: 'Checking the analysis engine',
    starting: 'The analysis engine is starting',
    ready: 'The analysis engine is ready',
    unreachable: 'The analysis engine is not answering',
  }[state]
  const tone = { ready: 'text-ok', unreachable: 'text-fail' }[state] || 'text-warn'
  return (
    <span className={cn('hidden items-center gap-1.5 px-2 text-xs md:inline-flex', tone)} title={label}>
      <Icon icon={faServer} />
      <span className="sr-only">{label}</span>
      <span aria-hidden="true">{state === 'ready' ? 'Ready' : state === 'unreachable' ? 'Offline' : 'Starting'}</span>
    </span>
  )
}

// While the free server wakes: a calm strip with elapsed time; pages show their own
// skeletons underneath, and actions stay disabled with the reason.
function BackendStrip() {
  const { state, elapsed, retry } = useBackend()
  if (state === 'ready') return null
  if (state === 'unreachable') {
    return (
      <div role="alert" className="border-b border-rule bg-sunken">
        <div className="mx-auto flex max-w-[1200px] items-center gap-3 px-6 py-3 text-sm">
          <Icon icon={faServer} className="text-fail" />
          <span className="flex-1">
            <span className="font-medium text-fail">The analysis engine is not answering</span>{' '}
            after {Math.floor(elapsed / 60)} min. It may be restarting.
          </span>
          <Button variant="secondary" onClick={retry}>
            <Icon icon={faRotateRight} /> Try again
          </Button>
        </div>
      </div>
    )
  }
  return (
    <div role="status" aria-live="polite" className="border-b border-rule bg-sunken">
      <div className="mx-auto flex max-w-[1200px] items-center gap-3 px-6 py-3 text-sm text-ink-2">
        <Skeleton className="h-2 w-2 rounded-full" />
        <span className="flex-1">
          Starting the analysis engine. It sleeps when idle on its free server and usually wakes
          within a minute.
        </span>
        <span className="tabular text-ink-3">{elapsed} s</span>
      </div>
    </div>
  )
}

// The access code: kept for this tab only, checked by the server before it is kept.
function AccessControl() {
  const { hasCode } = useAccess()
  const { ready } = useBackend()
  const dialog = useRef(null)
  const [code, setCode] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!error) return
    const t = setTimeout(() => setError(''), 8000)
    return () => clearTimeout(t)
  }, [error])

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    setAccessCode(code.trim())
    try {
      await api('/api/access/verify', { method: 'POST' })
      dialog.current?.close()
      setCode('')
    } catch (err) {
      setAccessCode('')
      setError(friendlyMessage(err))
    } finally {
      setBusy(false)
    }
  }

  if (hasCode) {
    return (
      <Button variant="quiet" onClick={() => setAccessCode('')} title="Forget the access code in this tab">
        <Icon icon={faLockOpen} className="text-ok" />
        <span className="hidden text-xs lg:inline">Access code set</span>
      </Button>
    )
  }
  return (
    <>
      <Button variant="quiet" onClick={() => dialog.current?.showModal()}>
        <Icon icon={faLock} />
        <span className="text-xs">Read-only</span>
      </Button>
      <dialog
        ref={dialog}
        aria-labelledby="access-title"
        className="m-auto w-[min(26rem,calc(100vw-2rem))] border border-rule-strong bg-surface p-0 text-ink backdrop:bg-black/40"
      >
        <form onSubmit={submit} className="p-6">
          <div className="flex items-start justify-between gap-4">
            <div>
              <p className="eyebrow mb-1">Access</p>
              <h2 id="access-title" className="text-lg font-semibold">
                Enter the access code
              </h2>
            </div>
            <Button variant="quiet" onClick={() => dialog.current?.close()} aria-label="Close">
              <Icon icon={faXmark} />
            </Button>
          </div>
          <p className="mt-2 text-sm text-ink-2">
            Starting analyses, uploading, approving and pushing to Zoho need the code. Without it
            you can browse real past runs.
          </p>
          <label htmlFor="access-code" className="mt-5 block text-sm font-medium">
            Access code
          </label>
          <input
            id="access-code"
            type="password"
            autoComplete="off"
            value={code}
            onChange={(e) => setCode(e.target.value)}
            className="mt-1.5 h-10 w-full border border-rule-strong bg-paper px-3 text-ink"
            required
          />
          {error && (
            <p role="alert" className="mt-2 text-sm text-fail">
              {error}
            </p>
          )}
          <div className="mt-5 flex justify-end gap-2">
            <Button variant="secondary" onClick={() => dialog.current?.close()}>
              Cancel
            </Button>
            <Button type="submit" disabled={!ready || busy || !code.trim()}>
              <Icon icon={faKey} /> {busy ? 'Checking' : 'Unlock'}
            </Button>
          </div>
          {!ready && <p className="mt-3 text-xs text-ink-3">Waiting for the analysis engine to start.</p>}
        </form>
      </dialog>
    </>
  )
}
