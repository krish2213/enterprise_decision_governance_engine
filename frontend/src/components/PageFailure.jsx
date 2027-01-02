import { ArrowRight, RotateCw, ScrollText } from 'lucide-react'
import { Component, useEffect } from 'react'
import { Link } from 'react-router-dom'

import { useBackend, useSession } from '../lib/backend'
import EdgeMark from './EdgeMark'
import Loading from './Loading'
import { ErrorState } from './States'

function Frame({ title, text, children }) {
  return (
    <div className="pf">
      <div>
        <EdgeMark className="pf-mark" />
        <h1>{title}</h1>
        <p>{text}</p>
        <div className="pf-btns">{children}</div>
      </div>
    </div>
  )
}

function Again({ onClick }) {
  return (
    <button type="button" className="btn btn-dark" onClick={onClick}>
      <RotateCw size={20} />
      Try again
    </button>
  )
}

// A whole page that can't be shown, inside the normal header (design: 05h, 05i, 05j). No
// answer from the server means it is asleep: the waking screen takes over and the page
// loads again once it answers.
export default function PageFailure({ error, onRetry }) {
  const { sleep } = useBackend()
  const { signedIn } = useSession()
  const kind = error?.kind
  const offline = kind === 'network' && Boolean(error.offline)
  const asleep = !offline && (kind === 'network' || kind === 'unreachable')
  useEffect(() => {
    if (asleep) sleep()
  }, [asleep, sleep])
  useEffect(() => {
    if (!offline || !onRetry) return undefined
    window.addEventListener('online', onRetry)
    return () => window.removeEventListener('online', onRetry)
  }, [offline, onRetry])

  if (asleep) return <Loading process="wake" />
  if (offline) {
    return (
      <Frame title={'You\u2019re offline'} text={'Check your internet connection. This page opens by itself when you\u2019re back.'}>
        <Again onClick={onRetry} />
      </Frame>
    )
  }
  // The same words for a wrong address, a missing analysis and a private one.
  if (kind === 'not_found') {
    return (
      <Frame title={'We can\u2019t find this page'} text="The link may be old or mistyped.">
        <Link to="/runs" className="btn btn-dark">
          Go to Prospects
          <ArrowRight size={20} />
        </Link>
      </Frame>
    )
  }
  // A refusal (sign in first, too many tries) is not a fault of ours: its own words.
  if (error?.status >= 400 && error.status < 500) {
    return (
      <div className="pad page">
        <ErrorState error={error} onRetry={onRetry} />
      </div>
    )
  }
  const logged = signedIn && error?.body?.error_id != null && error?.body?.run_id
  return (
    <Frame title={'This page couldn\u2019t load'} text="Something went wrong on our side. Your analyses and decisions are safe.">
      <Again onClick={onRetry} />
      {logged && (
        <Link to={`/runs/${encodeURIComponent(logged)}/errors`} className="btn">
          <ScrollText size={20} />
          See what happened
        </Link>
      )}
    </Frame>
  )
}

// A page that crashes shows the same screen; the header stays. Keyed by the address, so it
// clears when the page changes.
export class PageBoundary extends Component {
  state = { crashed: false }

  static getDerivedStateFromError() {
    return { crashed: true }
  }

  render() {
    if (!this.state.crashed) return this.props.children
    return (
      <main id="main">
        <PageFailure
          onRetry={() => {
            this.props.onRetry?.()
            this.setState({ crashed: false })
          }}
        />
      </main>
    )
  }
}
