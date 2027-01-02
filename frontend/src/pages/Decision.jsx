import { ArrowLeft, Check } from 'lucide-react'
import { useCallback, useEffect, useRef } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'

import { decisionMade } from '../components/Bell'
import Decide, { Reasons } from '../components/Decide'
import Finished from '../components/Finished'
import Loading from '../components/Loading'
import PageFailure from '../components/PageFailure'
import PastBanner from '../components/PastBanner'
import { StateBlock } from '../components/States'
import Sync from '../components/Sync'
import { useSession } from '../lib/backend'
import { sentence } from '../lib/format'
import { useApi } from '../lib/useApi'

// Decide, Sync and Finished at /runs/<id>/decision (design: 06 to 08e). Which one shows
// comes only from the saved status; Zoho's sign-in returns here with ?crm=<result>.

// `step`: 1 Decide, 2 Sync, 3 Finish. A step has a tick only if it happened.
function Rail({ step, sent }) {
  const states = step === 3 ? ['ok', sent ? 'ok' : 'no', 'ok'] : [step > 1 ? 'ok' : 'cur', step > 1 ? 'cur' : '', '']
  const lines = [false, step === 2 || (step === 3 && sent), step === 3 && sent]
  return (
    <ol className="rail" aria-label="Steps">
      {['Decide', 'Sync', 'Finish'].map((name, i) => (
        <li key={name} className={states[i] || undefined} aria-current={states[i] === 'cur' ? 'step' : undefined}>
          {i > 0 && <span className={`ln${lines[i] ? ' on' : ''}`} aria-hidden="true" />}
          <span className="rail-c">{states[i] === 'ok' ? <Check size={22} /> : i + 1}</span>
          {name}
          {states[i] === 'ok' && <span className="sr-only"> (done)</span>}
          {states[i] === 'no' && <span className="sr-only"> (not done)</span>}
        </li>
      ))}
    </ol>
  )
}

export function Numbers({ run }) {
  const out = run.final?.outcome?.final || run.outcome?.outcome
  const strength = run.evidence_strength?.percent
  return (
    <div className="dm2">
      {out && (
        <p>
          <strong>{sentence(out)}</strong>
          <span>outcome</span>
        </p>
      )}
      {strength != null && (
        <p>
          <strong className="num">{strength}%</strong>
          <span>evidence strength</span>
        </p>
      )}
    </div>
  )
}

function Top({ run, step, title }) {
  const head = useRef(null)
  const first = useRef(true)
  // The next step opens at its top, and the keyboard goes along.
  useEffect(() => {
    if (!first.current) {
      window.scrollTo(0, 0)
      head.current?.focus({ preventScroll: true })
    }
    first.current = false
  }, [step])
  return (
    <div className="pad dec-top">
      <div className="dec-nav">
        <Link className="bk" to={`/runs/${encodeURIComponent(run.run_id)}`}>
          <ArrowLeft size={18} />
          Back to result
        </Link>
        <Rail step={step} sent={run.finished?.sent} />
      </div>
      <PastBanner latest={run.result?.latest} />
      <div className={`dtop${step === 3 ? ' d3' : ''}`}>
        <h1 className="dh wrap-any" ref={head} tabIndex={-1}>
          {title}
        </h1>
        <Numbers run={run} />
      </div>
    </div>
  )
}

const STEPS = { awaiting_approval: 1, approved: 2 }

export default function Decision({ runId }) {
  const { signedIn } = useSession()
  const location = useLocation()
  const navigate = useNavigate()
  const crmResult = new URLSearchParams(location.search).get('crm')
  const { data: run, error, reload, set } = useApi(`/api/runs/${encodeURIComponent(runId)}`)

  // After a decision or finishing without syncing: the answer carried the analysis as it is
  // now. Any ?crm= has done its work.
  const refresh = useCallback(
    (now) => {
      decisionMade()
      if (crmResult) navigate(location.pathname, { replace: true })
      set(now)
    },
    [crmResult, location.pathname, navigate, set],
  )

  if (error && !run) return <PageFailure error={error} onRetry={reload} />
  if (!run) return <Loading process={crmResult ? 'back' : 'open'} />
  if (['queued', 'running', 'failed', 'stopped'].includes(run.status)) return <Navigate to={`/runs/${encodeURIComponent(runId)}`} replace />

  const org = run.org_name
  const step = STEPS[run.status] || 3
  const title = [`Should ${org} go to your sales team?`, `Sync ${org} to Zoho CRM`, run.finished?.title][step - 1]
  return (
    <>
      <Top run={run} step={step} title={title} />
      {step === 3 ? (
        <Finished run={run} />
      ) : signedIn ? (
        step === 1 ? <Decide run={run} onDone={refresh} /> : <Sync run={run} crmResult={crmResult} onDone={refresh} />
      ) : (
        <>
          <div className="pad">
            <p className="notice dec-notice" role="note">
              <span>
                Read-only. <Link to="/signin">Sign in</Link> to decide or sync to Zoho.
              </span>
            </p>
          </div>
          {step === 1 ? (
            <Reasons run={run} />
          ) : (
            <div className="pad dec-body">
              <StateBlock mark="notConfirmed" title="Approved. Waiting for the Zoho sign-in" text="Nothing has been sent yet." />
            </div>
          )}
        </>
      )}
    </>
  )
}
