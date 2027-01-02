import { ArrowRight, ChevronDown, Info, RotateCw } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'

import { api, personName } from '../lib/api'
import { saveOnce } from '../lib/decide'
import { friendlyMessage } from '../lib/errorWords'
import { fullDate, sentence } from '../lib/format'
import { usePoll } from '../lib/useApi'
import { ANSWER_MS, useWait } from '../lib/waits'
import Dialog, { DialogHead } from './Dialog'
import { withEdge } from './Edge'
import Status from './Status'
import { BusyButton } from './Wait'
import ZohoLogo from './ZohoLogo'

// Sync with Zoho CRM (design: 07 to 07k): what Zoho will receive, the sign-in, and the box
// that follows the server's job. What is shown comes only from the saved state (run.sync).

const ASK_MS = 1000 // how often the box asks for the saved progress
const DONE_MS = 900 // "is in your Zoho CRM", before Finished
const QUIET = 5 // answers missed in a row before the box says so
const ZOHO_SIGN_IN = /^https:\/\/accounts\.zoho\.[a-z.]+\/oauth\//

// What the sign-in came back with (?crm=): [what happened, what it means for the lead].
const NOTES = {
  cancelled: ['Zoho sign-in was cancelled.', 'Nothing was sent.'],
  other_region: ['This Zoho account is from another region.', 'Nothing was sent.'],
  expired: ['Your Zoho sign-in ran out.', 'Nothing was sent. Your decision is saved.'],
  missing_code: ['Zoho sign-in did not finish.', 'Nothing was sent.'],
  not_configured: ['Zoho sync isn\u2019t set up on the server.', 'Nothing was sent.'],
}

const Note = ({ children }) => (
  <p className="sy-note" role="status">
    <Info size={20} />
    <span>{children}</span>
  </p>
)

const Problem = ({ error }) =>
  error && (
    <p className="error-text" role="alert">
      {friendlyMessage(error)}
    </p>
  )

// Off to Zoho in this tab. The button stays busy until the page is gone; a page the browser
// brings back (its Back button) can be used again.
function useZoho(run, onChanged) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  useWait(busy, { process: 'zoho', run, line: false })
  useEffect(() => {
    const back = (e) => e.persisted && setBusy(false)
    window.addEventListener('pageshow', back)
    return () => window.removeEventListener('pageshow', back)
  }, [])
  const go = async () => {
    setBusy(true)
    setError(null)
    try {
      const { authorize_url: url } = await api(`/api/runs/${encodeURIComponent(run.run_id)}/crm/connect`, { method: 'POST', timeout: ANSWER_MS })
      if (!ZOHO_SIGN_IN.test(url)) throw new Error('The Zoho sign-in link was not valid.')
      window.location.assign(url)
    } catch (e) {
      setBusy(false)
      if (e.body?.run) onChanged(e.body.run) // another tab was faster
      else setError(e)
    }
  }
  return { busy, error, go }
}

function Art({ small }) {
  return (
    <div className={`z-art${small ? ' z-small' : ''}`} aria-hidden="true">
      <div className="z-cut" />
      <div className="z-l">
        <img src="/brand/edge-logo-dark.svg" alt="" />
      </div>
      <div className="z-r">
        <ZohoLogo width={small ? 130 : 220} height={small ? 56 : 96} hidden />
      </div>
    </div>
  )
}

function Connect({ open, onClose, run, zoho }) {
  const region = run.crm.regions[0]
  return (
    <Dialog open={open} onClose={() => !zoho.busy && onClose()} labelledBy="zt" className="zdlg">
      <Art />
      <div className="z-body">
        <h2 id="zt">Connect Zoho CRM</h2>
        <p>Sign in to Zoho to create this lead. You&rsquo;ll return here when it&rsquo;s done.</p>
        <dl className="kv">
          <div>
            <dt>Lead</dt>
            <dd className="wrap-any">{run.org_name}</dd>
          </div>
          <div>
            <dt>Outcome</dt>
            <dd>{sentence(run.final?.outcome?.final)}</dd>
          </div>
          <div>
            <dt>Zoho account</dt>
            <dd>Zoho CRM {region}</dd>
          </div>
        </dl>
        <Problem error={zoho.error} />
        <div className="z-btns">
          <BusyButton busy={zoho.busy} after={ArrowRight} className="btn btn-dark btn-lg" onClick={zoho.go}>
            Continue to Zoho
          </BusyButton>
          <button type="button" className="btn btn-lg" onClick={onClose} disabled={zoho.busy}>
            Cancel
          </button>
        </div>
      </div>
    </Dialog>
  )
}

// Always asked before finishing without syncing. The safe answer has the focus.
function Sure({ open, onClose, run, onDone }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  useWait(busy, { process: 'save', line: false })
  const finish = async () => {
    setBusy(true)
    setError(null)
    try {
      onDone(await saveOnce(run, 'crm/skip', { actor: personName() }))
    } catch (e) {
      setError(e)
      setBusy(false)
    }
  }
  return (
    <Dialog open={open} onClose={() => !busy && onClose()} role="alertdialog" labelledBy="su" describedBy="sd" className="sure">
      <h2 id="su">Are you sure you want to continue?</h2>
      <p id="sd" className="wrap-any">
        Confirming this action disables automatic lead creation in the CRM for this analysis of {run.org_name}. Any future lead updates will need to be entered manually.
      </p>
      <Problem error={error} />
      <div className="z-btns">
        <BusyButton busy={busy} className="btn btn-dark btn-lg" onClick={finish}>
          Continue
        </BusyButton>
        <button type="button" className="btn btn-lg" data-first onClick={onClose} disabled={busy}>
          Go back
        </button>
      </div>
    </Dialog>
  )
}

const HOW = [
  'Syncing creates one lead in your Zoho CRM and attaches the final report.',
  'You sign in on Zoho\u2019s own page. If this browser is already signed in to Zoho, you only confirm access.',
  'If a lead for the same company already exists, it is updated with the latest details. Its lead name, status and source are not changed, so your team\u2019s entries are kept.',
  'Please review an existing lead before syncing. If your team has edited it, we recommend finishing without syncing and updating the lead manually.',
]

function Learn({ about, onClose, regions }) {
  return (
    <>
      <Dialog open={about === 'how'} onClose={onClose} labelledBy="how-t" className="learn">
        <DialogHead id="how-t" title="How syncing works" onClose={onClose} />
        <ol>
          {HOW.map((t) => (
            <li key={t}>{t}</li>
          ))}
        </ol>
      </Dialog>
      <Dialog open={about === 'region'} onClose={onClose} labelledBy="reg-t" className="learn">
        <DialogHead id="reg-t" title="Regional availability" onClose={onClose} />
        <p>{withEdge('We are constantly expanding what {edge} can do. Zoho sync is currently available for accounts in the following regions:')}</p>
        <ul>
          {regions.map((r) => (
            <li key={r}>{r}</li>
          ))}
        </ul>
        <p>If you are signed in to Zoho with an account from another region, sign out there first, then sync again.</p>
      </Dialog>
    </>
  )
}

// ── the box that follows the job ──

const WHAT = {
  waiting: 'waiting',
  going: 'running',
  ok: 'confirmed',
  bad: 'failed',
}

function steps(sync) {
  const lead = sync.lead && sentence(sync.lead)
  const silent = sync.problem?.no_answer
  switch (sync.state) {
    case 'lead_failed':
      return [
        ['bad', silent ? 'Trying again won\u2019t create a second lead.' : 'Nothing was created. You can try again.'],
        ['waiting', 'Not started'],
      ]
    case 'report_failed':
      return [
        ['ok', lead],
        ['bad', `${silent ? 'Zoho didn\u2019t answer in time. ' : ''}The lead is safe. You can attach it again.`],
      ]
    case 'done':
      return [
        ['ok', lead],
        ['ok', 'Attached'],
      ]
    default:
      return lead
        ? [
            ['ok', lead],
            ['going', 'Attaching the report'],
          ]
        : [
            ['going', 'Creating'],
            ['waiting', 'Next'],
          ]
  }
}

function titleOf(sync, org) {
  if (sync.state === 'lead_failed') return sync.problem?.no_answer ? 'Zoho didn\u2019t answer in time' : 'Zoho didn\u2019t accept the lead'
  if (sync.state === 'report_failed') return `Lead ${sync.lead}. The report wasn\u2019t attached.`
  return sync.state === 'done' ? `${org} is in your Zoho CRM` : `Syncing ${org} to Zoho CRM`
}

function Details({ problem }) {
  const [open, setOpen] = useState(false)
  const code = [problem.code, problem.http_status && `HTTP ${problem.http_status}`].filter(Boolean).join(', ')
  const rows = [
    ['Zoho said', problem.message],
    ['Code', code],
    ['Time', fullDate(problem.at)],
  ].filter((r) => r[1])
  return (
    <>
      <button type="button" className="sy-more" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? 'Hide details' : 'View details'}
        <ChevronDown size={17} className={open ? 'up' : undefined} />
      </button>
      {open && (
        <dl className="sy-said ask">
          {rows.map(([k, v]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      )}
    </>
  )
}

// Follows the job until it has ended; `onEnd` gets the analysis as it is then. `finishing`
// and `error`: how finishing without the report is going.
function SyncBox({ run, note, finishing = false, error, onEnd, onAgain, onFinish, onDone }) {
  const [sync, setSync] = useState(run.sync)
  const [ended, setEnded] = useState(null)
  const [missed, setMissed] = useState(0)
  const running = sync.state === 'running'
  usePoll(
    async () => {
      try {
        const now = await api(`/api/runs/${encodeURIComponent(run.run_id)}/crm/sync`, { timeout: ANSWER_MS })
        setMissed(0)
        setSync(now.sync)
        if (now.run) setEnded(now.run)
      } catch {
        setMissed((n) => n + 1)
      }
    },
    ASK_MS,
    running,
  )
  useEffect(() => {
    if (!ended) return undefined
    const t = setTimeout(() => onEnd(ended), sync.state === 'done' ? DONE_MS : 0)
    return () => clearTimeout(t)
  }, [ended, sync.state, onEnd])

  const zoho = useZoho(run, onDone) // Attach again: a new sign-in, without the box before it
  const failed = sync.state === 'lead_failed' || sync.state === 'report_failed'
  return (
    <Dialog open labelledBy="sy" className="sybox">
      <Art small />
      <div className="sy-body">
        <h2 id="sy" className="wrap-any" aria-live="polite">
          {titleOf(sync, run.org_name)}
        </h2>
        <ol>
          {steps(sync).map(([state, text], i) => (
            <li key={i}>
              <Status is={WHAT[state]} size={26} />
              <div>
                <p className="sy-t">{i ? 'Final report' : 'Lead'}</p>
                <p>{text}</p>
              </div>
            </li>
          ))}
        </ol>
        {running && missed >= QUIET && <Note>{withEdge('{edge} isn\u2019t answering. This box tries again on its own.')}</Note>}
        {failed && sync.problem && <Details problem={sync.problem} />}
        {failed && note && <Note>{note}</Note>}
        <Problem error={zoho.error || error} />
        {failed && (
          <div className="z-btns">
            {sync.state === 'lead_failed' ? (
              <button type="button" className="btn btn-dark btn-lg" onClick={onAgain} disabled={finishing}>
                <RotateCw size={20} />
                Try again
              </button>
            ) : (
              <BusyButton busy={zoho.busy} icon={RotateCw} className="btn btn-dark btn-lg" onClick={zoho.go} disabled={finishing}>
                Attach again
              </BusyButton>
            )}
            <BusyButton busy={finishing} className="btn btn-lg" onClick={onFinish} disabled={zoho.busy}>
              {sync.state === 'lead_failed' ? 'Finish without syncing' : 'Finish without it'}
            </BusyButton>
          </div>
        )}
      </div>
    </Dialog>
  )
}

// A lead that is in Zoho without its report.
function ReportBox({ run, note, onEnd, onDone }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  useWait(busy, { process: 'save', line: false })
  const finish = async () => {
    setBusy(true)
    setError(null)
    try {
      onDone(await saveOnce(run, 'crm/skip', { actor: personName() }, (now) => now.sync?.state !== 'report_failed'))
    } catch (e) {
      setError(e)
      setBusy(false)
    }
  }
  return <SyncBox run={run} note={note?.[0]} finishing={busy} error={error} onEnd={onEnd} onFinish={finish} onDone={onDone} />
}

// ── the page ──

const NAMES = { No_of_Employees: 'Employees', Lead_Source: 'Lead source', Lead_Status: 'Lead status' }
const nameOf = (k) => NAMES[k] || k.replace(/^EDGE_/, 'edge ').replace(/_/g, ' ')

// Exactly the fields that will be sent. The lead's name is the company, so it is not repeated.
function leadRows(fields) {
  const main = ['Company', 'Email', 'Website', 'No_of_Employees', 'Lead_Source', 'Lead_Status']
  const extra = Object.keys(fields).filter((k) => ![...main, 'Last_Name', 'Description'].includes(k))
  const missing = { Email: 'Not publicly listed', Website: 'Not publicly listed', No_of_Employees: 'Not confirmed' }
  const shown = (v) => (typeof v === 'number' ? v.toLocaleString('en-US') : v)
  return [...main, ...extra].map((k) => [nameOf(k), shown(fields[k]), missing[k]]).filter(([, v, none]) => v || none)
}

export default function Sync({ run, note, numbers, onDone }) {
  const [open, setOpen] = useState(null) // 'connect' | 'sure' | 'how' | 'region'
  const [boxed, setBoxed] = useState(!note) // the box of a failed sync, until it is put away
  const shut = useCallback(() => setOpen(null), [])
  const zoho = useZoho(run, onDone)
  const fields = run.lead.fields
  const noReport = run.sync?.state === 'report_failed'
  const box = run.sync && (run.sync.state === 'running' || (run.sync.state === 'lead_failed' && boxed))
  return (
    <div className="pad ask v2 sy">
      <section>
        <h1 className="dh wrap-any" tabIndex={-1}>
          Sync {run.org_name} to Zoho CRM
        </h1>
        <h2>What Zoho will receive</h2>
        <h3>Lead information</h3>
        <dl className="kv">
          {leadRows(fields).map(([k, v, none]) => (
            <div key={k}>
              <dt>{k}</dt>
              <dd className="wrap-any">{v || <span className="muted">{none}</span>}</dd>
            </div>
          ))}
        </dl>
        <h3>Lead description</h3>
        <p className="sy-desc wrap-any">{fields.Description}</p>
      </section>
      <div className="sy-r">
        {numbers}
        <section className="send-box" aria-label="Zoho CRM">
          <ZohoLogo />
          <ul>
            <li>
              Create a lead with the final report.{' '}
              <button type="button" className="ul" aria-label="Learn more about syncing" onClick={() => setOpen('how')}>
                Learn more
              </button>
            </li>
            <li>
              Subject to regional availability.{' '}
              <button type="button" className="ul" aria-label="Learn more about regional availability" onClick={() => setOpen('region')}>
                Learn more
              </button>
            </li>
          </ul>
          {note && !noReport && <Note>{note.join(' ')}</Note>}
          <div className="send-btns">
            <button type="button" className="btn btn-dark btn-lg" onClick={() => setOpen('connect')}>
              Sync to Zoho CRM
              <ArrowRight size={20} />
            </button>
            <button type="button" className="btn btn-lg" onClick={() => setOpen('sure')}>
              Finish without syncing
            </button>
          </div>
        </section>
      </div>
      {box && (
        <SyncBox
          key={run.sync.state}
          run={run}
          onEnd={onDone}
          onDone={onDone}
          onAgain={() => {
            setBoxed(false)
            setOpen('connect')
          }}
          onFinish={() => setOpen('sure')}
        />
      )}
      {noReport && <ReportBox run={run} note={note} onEnd={onDone} onDone={onDone} />}
      <Connect open={open === 'connect'} onClose={shut} run={run} zoho={zoho} />
      <Sure open={open === 'sure'} onClose={shut} run={run} onDone={onDone} />
      <Learn about={open} onClose={shut} regions={run.crm.regions} />
    </div>
  )
}

export const noteOf = (result) => NOTES[result] || null
