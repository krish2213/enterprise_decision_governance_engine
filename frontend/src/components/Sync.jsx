import { ArrowRight } from 'lucide-react'
import { useCallback, useEffect, useRef, useState } from 'react'

import { api, personName } from '../lib/api'
import { friendlyMessage } from '../lib/errorWords'
import { sentence } from '../lib/format'
import { useWait } from '../lib/waits'
import Dialog from './Dialog'
import { withEdge } from './Edge'
import { ErrorState } from './States'
import Status from './Status'
import ZohoLogo from './ZohoLogo'

// ── Send to Zoho ──
const FIELD_ORDER = ['Company', 'Last_Name', 'Email', 'Website', 'No_of_Employees', 'Lead_Source', 'Lead_Status', 'Description']
const fieldName = (k) => k === 'No_of_Employees' ? 'Employees' : sentence(String(k).replace(/^EDGE_/, 'EDGE ').replace(/_/g, ' '))

const RESULT_STATES = {
  failed: ['failed', 'Zoho didn\u2019t accept the lead', 'Nothing was created in Zoho. Your approval is saved, so you can try again.'],
  cancelled: ['info', 'The Zoho sign-in was cancelled', 'Nothing was sent. Your approval is saved.'],
  expired: ['info', 'Your Zoho sign-in ran out', 'Nothing was sent. Your approval is saved.'],
  india_only: ['failed', 'That Zoho account is not in India', '{edge} sends leads only to Zoho\u2019s India data centre. Sign in with an account there. Nothing was sent.'],
}

export default function Sync({ run, crmResult, onDone }) {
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
