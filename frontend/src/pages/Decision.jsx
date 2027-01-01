import { ArrowRight, Check, CircleQuestionMark, Download, ExternalLink, Pencil, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'

import { decisionMade } from '../components/Bell'
import Dialog from '../components/Dialog'
import { withEdge } from '../components/Edge'
import Loading from '../components/Loading'
import PageFailure from '../components/PageFailure'
import { ErrorState, StateBlock, TryAgain } from '../components/States'
import Status from '../components/Status'
import { api, personName } from '../lib/api'
import { useSession } from '../lib/backend'
import { friendlyMessage } from '../lib/errorWords'
import { OUTCOMES, sentence } from '../lib/format'
import { holdWords, matchTitle, plainText } from '../lib/plain'
import { useApi } from '../lib/useApi'

// Decide, Send to Zoho and Finished (design: Decision.dc.html, DecisionZoho, DecisionDone)
// at /runs/<id>/decision. A person makes every decision: nothing here approves, rejects
// or sends by itself. Decisions are final; each button is locked while its request runs.
// Zoho's sign-in returns here with ?crm=<result>.

const STRIP = /^(Confirmed|Not supported):\s*/

function Rail({ step }) {
  const steps = ['Decide', 'Send', 'Finish']
  return (
    <ol className="rail" aria-label="Steps">
      {steps.map((s, i) => {
        const n = i + 1
        const done = n < step || step === 4
        const cur = n === step
        return (
          <li key={s} className={`${done ? 'ok' : ''}${cur ? ' cur' : ''}`} aria-current={cur ? 'step' : undefined}>
            {i > 0 && <span className={`ln${n <= step || step === 4 ? ' on' : ''}`} aria-hidden="true" />}
            <span className="rail-c">{done ? <Check size={18} /> : n}</span>
            {s}
            {done && <span className="sr-only"> (done)</span>}
          </li>
        )
      })}
    </ol>
  )
}

export function Top({ run, step, title }) {
  const s = run.evidence_strength
  const final = run.final?.outcome
  const out = final?.final || run.outcome?.outcome
  return (
    <div className="pad dec-top">
      <div className="dec-nav">
        <Link to={`/runs/${encodeURIComponent(run.run_id)}`}>Back to the result</Link>
        <Rail step={step} />
      </div>
      <div className="dtop">
        <h1 className="dh wrap-any" aria-live="polite">
          {title}
        </h1>
        <div className="dm2">
          {out && (
            <p>
              <strong>{sentence(out)}</strong>
              <span>{final?.changed ? 'changed outcome' : 'outcome'}</span>
            </p>
          )}
          {s?.percent != null && (
            <p>
              <strong className="num">{s.percent}%</strong>
              <span>evidence strength</span>
            </p>
          )}
        </div>
      </div>
    </div>
  )
}

// ── Decide ──
function goTitle(g, run) {
  const m = run.need_matrix
  const it = (m?.needs || []).find((n) => n.id === g.item)
  const fallback = plainText(g.text.replace(STRIP, ''), run)
  if (g.kind === 'timing') return [g.statement || fallback, g.month ? `Dated ${g.month}.` : 'No date stated.']
  if (g.kind === 'need' && it) return [it.statement, it.kind === 'stated_priority' ? 'A stated priority, confirmed.' : 'A need, confirmed.']
  if (g.kind === 'match' && it) {
    const s = (m?.services || []).find((x) => x.id === it.match?.service_id)
    return [s ? matchTitle(s.statement, it.statement) : fallback, `${it.match?.label || 'A'} match, confirmed.`]
  }
  return [fallback, '']
}

function Reasons({ run }) {
  const r = run.reasons
  const go = r?.go_ahead || []
  const hold = r?.hold_back || []
  return (
    <section className="split">
      <div className="scut" aria-hidden="true" />
      <div className="sl">
        <h2 className="split-h">Reasons to go ahead</h2>
        {go.length ? (
          <ul className="rs">
            {go.map((g, i) => {
              const [t, d] = goTitle(g, run)
              return (
                <li key={i}>
                  <Status is="confirmed" size={24} />
                  <div>
                    <p className="rs-t wrap-any">{t}</p>
                    {d && <p className="rs-d">{d}</p>}
                  </div>
                </li>
              )
            })}
          </ul>
        ) : (
          <p className="rs-d">{r?.reason || 'No claim was confirmed by the second model.'}</p>
        )}
      </div>
      <div className="sr">
        <h2 className="split-h">Reasons to hold back</h2>
        {hold.length ? (
          <ul className="rs">
            {hold.map((h, i) => (
              <li key={i}>
                <CircleQuestionMark size={24} />
                <div>
                  <p className="rs-t wrap-any">
                    {holdWords(h, run)}
                    {h.deciding && <span className="tag">Decides the outcome</span>}
                  </p>
                  {h.why && <p className="rs-d wrap-any">{plainText(h.why, run, { model: true })}</p>}
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="rs-d">{r ? 'Nothing holds this outcome back.' : 'This run has no record of reasons.'}</p>
        )}
      </div>
    </section>
  )
}

function CrmNotice({ crm }) {
  if (!crm || crm.sends) return null
  return (
    <div className="notice dec-notice" role="note">
      <Status is={crm.mode === 'invalid' ? 'failed' : 'skipped'} size={26} />
      <div>
        <p style={{ margin: 0, fontWeight: 600 }}>{crm.mode === 'invalid' ? 'The Zoho setting is not valid' : 'Zoho sending is off'}</p>
        <p style={{ margin: '2px 0 0' }}>
          {crm.mode === 'invalid'
            ? 'Approving will fail until the server\u2019s CRM setting is fixed. Rejecting still works.'
            : 'Approving records your decision and sends nothing to Zoho CRM.'}
        </p>
      </div>
    </div>
  )
}

export function Decide({ run, onDone }) {
  const [ask, setAsk] = useState(null) // 'approve' | 'change' | 'reject'
  const [to, setTo] = useState('')
  const [why, setWhy] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const lock = useRef(false)
  const name = personName() || 'you'
  const current = run.outcome?.outcome
  const others = OUTCOMES.filter((o) => o !== current)
  const org = run.org_name
  const sends = run.crm?.sends

  const submit = async () => {
    if (lock.current) return
    const needsWhy = ask !== 'approve'
    if (needsWhy && !why.trim()) return
    if (ask === 'change' && !to) return
    lock.current = true
    setBusy(true)
    setError(null)
    const body = { actor: personName() || '', reason: why.trim() }
    if (ask === 'change') Object.assign(body, { override_outcome: to, override_reason: why.trim() })
    try {
      await api(`/api/runs/${encodeURIComponent(run.run_id)}/${ask === 'reject' ? 'reject' : 'approve'}`, { method: 'POST', body })
      onDone()
    } catch (e) {
      setError(e)
      lock.current = false
      setBusy(false)
    }
  }

  const options = [
    ['approve', Check, 'Approve', `Agree with ${sentence(current)}.${sends ? ` You can then send ${org} to Zoho CRM.` : ''}`],
    ['change', Pencil, 'Change the outcome', `Approve a different outcome and record why.${sends ? ' You can then send it.' : ''}`],
    ['reject', X, 'Reject', 'Close this lead and record why. Nothing goes to Zoho CRM.'],
  ]
  const titles = { approve: `Approve ${sentence(current)}?`, change: 'Change the outcome', reject: `Reject ${org}?` }
  const confirmText = { approve: 'Approve', change: 'Approve the new outcome', reject: 'Reject' }
  const missing = ask && ((ask !== 'approve' && !why.trim()) || (ask === 'change' && !to))

  return (
    <div className="ask">
      <Reasons run={run} />
      <div className="pad dec-body">
        <CrmNotice crm={run.crm} />
        <div className="opts" role="group" aria-label="Your decision">
          {options.map(([k, OptionIcon, t, d]) => (
            <button
              key={k}
              type="button"
              className={`opt${k === 'approve' ? ' opt-main' : ''}`}
              aria-pressed={ask === k}
              disabled={busy}
              onClick={() => {
                setAsk(k)
                setError(null)
              }}
            >
              <OptionIcon size={26} />
              <span className="opt-t">{t}</span>
              <span>{d}</span>
            </button>
          ))}
        </div>
        {ask && (
          <form
            className="ask ask-box"
            onSubmit={(e) => {
              e.preventDefault()
              submit()
            }}
          >
            <h2 className="ask-h">{titles[ask]}</h2>
            <div className="af">
              {ask === 'change' && (
                <div>
                  <label className="label" htmlFor="oc">
                    New outcome
                  </label>
                  <select id="oc" className="field" value={to} onChange={(e) => setTo(e.target.value)} required>
                    <option value="">Choose one</option>
                    {others.map((o) => (
                      <option key={o} value={o}>
                        {sentence(o)}
                      </option>
                    ))}
                  </select>
                </div>
              )}
              <div style={{ flex: '1 1 420px' }}>
                <label className="label" htmlFor="wy">
                  Reason{ask === 'approve' ? ' (optional)' : ''}
                </label>
                <textarea id="wy" className="field" rows={2} maxLength={2000} value={why} onChange={(e) => setWhy(e.target.value)} required={ask !== 'approve'} />
              </div>
            </div>
            {error && (
              <p className="error-text" role="alert">
                {friendlyMessage(error)}
              </p>
            )}
            <div className="ask-btns">
              <button type="submit" className="btn btn-dark" disabled={busy || !!missing} aria-disabled={busy || !!missing}>
                {busy ? 'Recording\u2026' : confirmText[ask]}
              </button>
              <button type="button" className="btn" onClick={() => setAsk(null)} disabled={busy}>
                Back
              </button>
            </div>
          </form>
        )}
        <p className="dec-foot">Decisions are final and recorded as {name}.</p>
      </div>
    </div>
  )
}

// ── Send to Zoho ──
const FIELD_ORDER = ['Company', 'Last_Name', 'Lead_Source', 'Lead_Status', 'Description']
const fieldName = (k) => sentence(String(k).replace(/^EDGE_/, 'EDGE ').replace(/_/g, ' '))

function ZohoLogo({ width = 260, height = 110 }) {
  return <img src="/brand/zoho-crm.svg" alt="Zoho CRM" style={{ flex: 'none', display: 'block', width, height, objectFit: 'contain' }} />
}

const RESULT_STATES = {
  failed: ['failed', 'Zoho didn\u2019t accept the lead', 'Nothing was created in Zoho. Your approval is saved, so you can try again.'],
  cancelled: ['info', 'The Zoho sign-in was cancelled', 'Nothing was sent. Your approval is saved.'],
  expired: ['info', 'Your Zoho sign-in ran out', 'Nothing was sent. Your approval is saved.'],
  india_only: ['failed', 'That Zoho account is not in India', '{edge} sends leads only to Zoho\u2019s India data centre. Sign in with an account there. Nothing was sent.'],
}

export function Send({ run, crmResult, onDone }) {
  const id = encodeURIComponent(run.run_id)
  const [preview, setPreview] = useState(null)
  const [pError, setPError] = useState(null)
  const [open, setOpen] = useState(false)
  const [going, setGoing] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const lock = useRef(false)

  const loadPreview = useCallback(() => {
    setPError(null)
    api(`/api/runs/${id}/crm/preview`)
      .then(setPreview)
      .catch(setPError)
  }, [id])
  useEffect(() => {
    loadPreview()
  }, [loadPreview])

  const connect = async () => {
    if (lock.current) return
    lock.current = true
    setBusy(true)
    setError(null)
    try {
      const r = await api(`/api/runs/${id}/crm/connect`, { method: 'POST' })
      const url = r?.authorize_url
      if (!url || !/^https:\/\/accounts\.zoho\.in\//.test(url)) throw new Error('The Zoho sign-in link was not valid.')
      setGoing(true)
      window.location.assign(url)
    } catch (e) {
      setError(e)
      lock.current = false
      setBusy(false)
    }
  }
  const skip = async () => {
    if (lock.current) return
    lock.current = true
    setBusy(true)
    setError(null)
    try {
      await api(`/api/runs/${id}/crm/skip`, { method: 'POST', body: { actor: personName() || '' } })
      onDone()
    } catch (e) {
      setError(e)
      lock.current = false
      setBusy(false)
    }
  }

  if (going) return <Loading process="zoho" run={run} />
  const fields = preview?.lead?.fields || {}
  const keys = [...FIELD_ORDER.filter((k) => k in fields), ...Object.keys(fields).filter((k) => !FIELD_ORDER.includes(k))]
  const state = RESULT_STATES[crmResult]
  const out = run.final?.outcome?.final || run.outcome?.outcome

  return (
    <div className="pad ask v2 dec-body">
      <section>
        {state && (
          <ul className="srow" style={{ marginBottom: 28 }}>
            <li>
              <Status is={state[0]} />
              <div style={{ flex: 1, minWidth: 0 }}>
                <p className="t">{state[1]}</p>
                <p className="d">{crmResult === 'failed' && run.final?.crm?.message ? `${run.final.crm.message} ` : ''}{withEdge(state[2])}</p>
              </div>
            </li>
          </ul>
        )}
        <h2 className="h-sm">The lead Zoho will receive</h2>
        {pError && <ErrorState error={pError} onRetry={loadPreview} />}
        {!preview && !pError && <p className="muted">Loading the lead.</p>}
        {preview && (
          <dl className="kv">
            {keys.map((k) => (
              <div key={k}>
                <dt>{fieldName(k)}</dt>
                <dd className="wrap-any">{fields[k] == null || fields[k] === '' ? 'Not recorded' : String(fields[k])}</dd>
              </div>
            ))}
          </dl>
        )}
      </section>
      <section className="send-box">
        <ZohoLogo />
        <p className="send-t">Creates one lead in your Zoho CRM. If {run.org_name} is already there, its lead is updated.</p>
        {error && (
          <p className="error-text" role="alert">
            {friendlyMessage(error)}
          </p>
        )}
        <div className="send-btns">
          <button type="button" className="btn btn-dark btn-lg" onClick={() => setOpen(true)} disabled={busy || !preview}>
            {state ? 'Connect Zoho again' : 'Send to Zoho CRM'}
            <ArrowRight size={20} />
          </button>
          <button type="button" className="btn btn-lg" onClick={skip} disabled={busy}>
            Finish without sending
          </button>
        </div>
      </section>
      <Dialog open={open} onClose={() => !busy && setOpen(false)} labelledBy="zt" className="zdlg">
        <div className="z-art" aria-hidden="true">
          <div className="z-cut" />
          <div className="z-l">
            <img src="/brand/edge-logo-dark.svg" alt="" style={{ height: 56, width: 'auto' }} />
          </div>
          <div className="z-r">
            <ZohoLogo width={220} height={96} />
          </div>
        </div>
        <div className="z-body">
          <h2 id="zt" className="h-lg" style={{ fontSize: 28 }}>
            Connect Zoho CRM
          </h2>
          <p className="muted" style={{ margin: '10px 0 0' }}>
            Sign in to Zoho to create this lead. You&rsquo;ll return here when it&rsquo;s done.
          </p>
          <dl className="kv" style={{ marginTop: 22 }}>
            <div>
              <dt>Lead</dt>
              <dd className="wrap-any">{run.org_name}</dd>
            </div>
            {out && (
              <div>
                <dt>Outcome</dt>
                <dd>{sentence(out)}</dd>
              </div>
            )}
            <div>
              <dt>Zoho region</dt>
              <dd>India</dd>
            </div>
          </dl>
          {error && (
            <p className="error-text" role="alert">
              {friendlyMessage(error)}
            </p>
          )}
          <div className="ask-btns">
            <button type="button" className="btn btn-dark" onClick={connect} disabled={busy}>
              {busy ? 'Opening Zoho\u2026' : 'Continue to Zoho'}
              <ArrowRight size={20} />
            </button>
            <button type="button" className="btn" onClick={() => setOpen(false)} disabled={busy}>
              Cancel
            </button>
          </div>
        </div>
      </Dialog>
    </div>
  )
}

// ── Finished ──
export function Finished({ run }) {
  const f = run.final || {}
  const crm = f.crm || {}
  const lead = crm.lead || run.crm_lead || {}
  const decision = f.decision?.decision
  const out = f.outcome?.final || run.outcome?.outcome
  const id = encodeURIComponent(run.run_id)
  const link = lead.link && /^https:\/\//.test(lead.link) ? lead.link : null
  let body
  if (decision === 'rejected' || run.status === 'rejected') {
    body = (
      <>
        <p className="fin-t">You rejected {run.org_name}. Nothing was sent to Zoho CRM.</p>
        {f.decision?.reason && <p className="fin-why wrap-any">Reason: {f.decision.reason}</p>}
      </>
    )
  } else if (crm.result === 'sent' && lead.lead_id) {
    body = (
      <>
        <div className="fin-z">
          <ZohoLogo width={168} height={68} />
          <p>
            <Status is="confirmed" size={26} />
            Lead created
          </p>
        </div>
        <dl className="kv" style={{ marginBottom: 22 }}>
          <div>
            <dt>Lead ID</dt>
            <dd className="num wrap-any">{lead.lead_id}</dd>
          </div>
          {out && (
            <div>
              <dt>Outcome</dt>
              <dd>{sentence(out)}</dd>
            </div>
          )}
        </dl>
        {link && (
          <a className="btn" href={link} target="_blank" rel="noopener noreferrer">
            <ExternalLink size={20} />
            Open the lead in Zoho
          </a>
        )}
      </>
    )
  } else if (crm.result === 'sent') {
    body = <p className="fin-t">Zoho accepted the lead, but returned no lead ID.</p>
  } else {
    const off = run.crm?.mode === 'off' || /off on this server/.test(crm.text || '')
    body = (
      <p className="fin-t">
        {off
          ? 'Your decision is recorded. Zoho sending is off on this server, so nothing was sent.'
          : `You finished without sending. ${run.org_name} was not sent to Zoho CRM.`}
      </p>
    )
  }
  return (
    <div className="pad ask v3 dec-body">
      <section>{body}</section>
      <section className="rep">
        <div className="rep-sheet sheet" aria-hidden="true">
          <img src="/brand/edge-logo-light.svg" alt="" style={{ height: 14, width: 'auto' }} />
          <p className="rep-sheet-t">{run.org_name}</p>
          <span />
          <span />
          <span />
          <span className="short" />
        </div>
        <div className="rep-copy">
          <h2 className="h-lg" style={{ fontSize: 28 }}>
            Final report
          </h2>
          <p>The outcome, every quote, your decision and the Zoho result.</p>
          <Link to={`/runs/${id}/report`} className="btn btn-orange btn-lg">
            <Download size={20} />
            Download PDF
          </Link>
        </div>
      </section>
    </div>
  )
}

function finishedTitle(run) {
  const f = run.final || {}
  if (run.status === 'rejected') return `${run.org_name} is closed`
  if (f.crm?.result === 'sent') return `${run.org_name} is with your sales team`
  return 'Your decision is recorded'
}

export default function Decision({ runId }) {
  const { signedIn } = useSession()
  const location = useLocation()
  const navigate = useNavigate()
  const crmResult = new URLSearchParams(location.search).get('crm')
  const { data: run, error, loading, reload } = useApi(`/api/runs/${encodeURIComponent(runId)}`)

  const refresh = useCallback(() => {
    // After a decision or "finish without sending": drop any ?crm= and read the run again.
    decisionMade()
    if (crmResult) navigate(location.pathname, { replace: true })
    reload()
  }, [crmResult, location.pathname, navigate, reload])

  if (error) return <PageFailure error={error} onRetry={reload} />
  if (!run || loading) return <Loading process={crmResult ? 'back' : 'open'} run={run} />
  if (['queued', 'running'].includes(run.status)) return <Navigate to={`/runs/${encodeURIComponent(runId)}`} replace />

  if (run.status === 'failed' || run.status === 'stopped') {
    return (
      <div className="pad page">
        <StateBlock
          mark={run.status === 'stopped' ? 'skipped' : 'failed'}
          title={run.status === 'stopped' ? 'Stopped' : 'This run stopped before an outcome'}
          text="There is nothing to decide. Start a new analysis to try again."
          action={
            <Link to={`/runs/${encodeURIComponent(runId)}`} className="btn btn-sm">
              See what was found
            </Link>
          }
        />
      </div>
    )
  }

  const readOnlyNote = !signedIn && (
    <div className="pad">
      <p className="notice" role="note">
        Read-only. <Link to="/signin">Sign in</Link> to decide or send to Zoho.
      </p>
    </div>
  )

  if (run.status === 'awaiting_approval') {
    return (
      <>
        <Top run={run} step={1} title={`Should ${run.org_name} go to your sales team?`} />
        {signedIn ? (
          <Decide run={run} onDone={refresh} />
        ) : (
          <>
            {readOnlyNote}
            <Reasons run={run} />
            <div style={{ height: 56 }} />
          </>
        )}
      </>
    )
  }
  if (run.status === 'approved') {
    return (
      <>
        <Top run={run} step={2} title={`Send ${run.org_name} to Zoho CRM`} />
        {signedIn ? (
          <Send run={run} crmResult={crmResult} onDone={refresh} />
        ) : (
          <>
            {readOnlyNote}
            <div className="pad dec-body">
              <StateBlock mark="notConfirmed" title="Approved. Waiting for the Zoho sign-in" text="Nothing has been sent yet." />
            </div>
          </>
        )}
      </>
    )
  }
  return (
    <>
      <Top run={run} step={4} title={finishedTitle(run)} />
      {crmResult === 'not_waiting' && (
        <div className="pad">
          <p className="notice" role="note">
            This run was no longer waiting for Zoho, so nothing more was sent. Its result is below.
          </p>
        </div>
      )}
      <Finished run={run} />
      <div style={{ height: 8 }} />
      {crmResult === 'pushed' && run.final?.crm?.result !== 'sent' && (
        <div className="pad">
          <TryAgain onClick={reload}>Check again</TryAgain>
        </div>
      )}
    </>
  )
}
