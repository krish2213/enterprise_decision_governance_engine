import { ArrowRight, Check, CircleQuestionMark, Download, ExternalLink, Pencil, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom'

import { decisionMade } from '../components/Bell'
import Dialog from '../components/Dialog'
import { withEdge } from '../components/Edge'
import Loading from '../components/Loading'
import PageFailure from '../components/PageFailure'
import PastBanner from '../components/PastBanner'
import { ErrorState, StateBlock, TryAgain } from '../components/States'
import Status from '../components/Status'
import { api, personName } from '../lib/api'
import { useWait } from '../lib/waits'
import { useSession } from '../lib/backend'
import { friendlyMessage } from '../lib/errorWords'
import { OUTCOMES, sentence } from '../lib/format'
import { useApi } from '../lib/useApi'

// Decide, Send to Zoho and Finished (design: Decision.dc.html, DecisionZoho, DecisionDone)
// at /runs/<id>/decision. A person makes every decision: nothing here approves, rejects
// or sends by itself. Decisions are final; each button is locked while its request runs.
// Zoho's sign-in returns here with ?crm=<result>.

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
      <PastBanner latest={run.result?.latest} />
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

// ── Decide ── the reasons come from the server in the words of this analysis.
function ReasonList({ rows, mark, none }) {
  if (!rows.length) return <p className="rs-d">{none}</p>
  return (
    <ul className="rs">
      {rows.map((r) => (
        <li key={r.id}>
          {mark}
          <div>
            <p className="rs-t wrap-any">
              {r.title}
              {r.deciding && <span className="tag">Decides the outcome</span>}
            </p>
            <p className="rs-d wrap-any">{r.line}</p>
          </div>
        </li>
      ))}
    </ul>
  )
}

function Reasons({ run }) {
  const r = run.result?.reasons
  return (
    <section className="split">
      <div className="scut" aria-hidden="true" />
      <div className="sl">
        <h2 className="split-h">Reasons to go ahead</h2>
        <ReasonList rows={r?.for || []} mark={<Status is="confirmed" size={24} />} none="No claim was confirmed by Quality Assurance." />
      </div>
      <div className="sr">
        <h2 className="split-h">Reasons to hold back</h2>
        <ReasonList rows={r?.against || []} mark={<CircleQuestionMark size={24} />} none={run.outcome ? 'Nothing holds this outcome back.' : 'This analysis has no record of reasons.'} />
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
  useWait(busy, { process: 'save', line: false })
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
      const r = await api(`/api/runs/${encodeURIComponent(run.run_id)}/${ask === 'reject' ? 'reject' : 'approve'}`, { method: 'POST', body })
      onDone(r.run)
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
const FIELD_ORDER = ['Company', 'Last_Name', 'Email', 'Website', 'No_of_Employees', 'Lead_Source', 'Lead_Status', 'Description']
const fieldName = (k) => k === 'No_of_Employees' ? 'Employees' : sentence(String(k).replace(/^EDGE_/, 'EDGE ').replace(/_/g, ' '))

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
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const lock = useRef(false)
  useWait(busy, { process: open ? 'zoho' : 'save', run, line: false })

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
      const r = await api(`/api/runs/${id}/crm/skip`, { method: 'POST', body: { actor: personName() || '' } })
      onDone(r.run)
    } catch (e) {
      setError(e)
      lock.current = false
      setBusy(false)
    }
  }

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
const PDF_MS = 60_000

// The final report, straight to a file. A failure changes nothing else on the page.
function DownloadReport({ id }) {
  const [state, setState] = useState('ready') // 'ready' | 'busy' | 'failed'
  const download = async () => {
    setState('busy')
    try {
      const { blob, name } = await api(`/api/runs/${id}/report.pdf`, { pdf: true, timeout: PDF_MS })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = name
      a.click()
      setTimeout(() => URL.revokeObjectURL(url), PDF_MS)
      setState('ready')
    } catch {
      setState('failed')
    }
  }
  if (state === 'failed') {
    return (
      <div role="alert">
        <p className="rep-bad">The report couldn&rsquo;t be prepared. The result and your decision are saved.</p>
        <TryAgain onClick={download} />
      </div>
    )
  }
  return (
    <button type="button" className="btn btn-orange btn-lg" onClick={download} disabled={state === 'busy'} aria-live="polite">
      <Download size={20} />
      {state === 'busy' ? 'Preparing' : 'Download PDF'}
    </button>
  )
}

export function Finished({ run }) {
  const { signedIn } = useSession()
  const f = run.final
  const { decision, zoho } = f.words
  const lead = f.crm?.lead || {}
  const sent = f.crm?.result === 'sent'
  const why = f.outcome?.override_reason || f.decision?.reason
  const id = encodeURIComponent(run.run_id)
  const link = lead.link && /^https:\/\//.test(lead.link) ? lead.link : null
  const rows = [
    ['Final decision', decision.text],
    ['Reason given', why],
    ['Lead ID', sent && (lead.lead_id || 'Zoho returned no lead ID')],
  ].filter((r) => r[1])
  const body = (
    <>
      {sent ? (
        <div className="fin-z">
          <ZohoLogo width={168} height={68} />
          <p>
            <Status is="confirmed" size={26} />
            {zoho.title}
          </p>
        </div>
      ) : (
        <p className="fin-t">{zoho.title}</p>
      )}
      {zoho.line && <p className="muted">{zoho.line}</p>}
      <dl className="kv fin-kv">
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd className="wrap-any">{v}</dd>
          </div>
        ))}
      </dl>
      {link && (
        <a className="btn" href={link} target="_blank" rel="noopener noreferrer">
          <ExternalLink size={20} />
          Open the lead in Zoho
        </a>
      )}
    </>
  )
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
          <p>The outcome, the evidence, your decision and the Zoho result.</p>
          {signedIn ? (
            <DownloadReport id={id} />
          ) : (
            <p>
              <Link to="/signin">Sign in</Link> to download it.
            </p>
          )}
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
  const { data: run, error, reload, set } = useApi(`/api/runs/${encodeURIComponent(runId)}`)

  // After a decision or "finish without sending": the answer carried the analysis as it is
  // now. Any ?crm= has done its work.
  const refresh = useCallback((now) => {
    decisionMade()
    if (crmResult) navigate(location.pathname, { replace: true })
    set(now)
  }, [crmResult, location.pathname, navigate, set])

  if (error) return <PageFailure error={error} onRetry={reload} />
  if (!run) return <Loading process={crmResult ? 'back' : 'open'} run={run} />
  if (['queued', 'running', 'failed', 'stopped'].includes(run.status)) return <Navigate to={`/runs/${encodeURIComponent(runId)}`} replace />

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
