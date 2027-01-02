import { ArrowRight, Files, FileText, Plus, Upload, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'

import Dialog from '../components/Dialog'
import Edge from '../components/Edge'
import { ErrorState, StateBlock } from '../components/States'
import Status from '../components/Status'
import { BusyButton, Late } from '../components/Wait'
import { api, personName } from '../lib/api'
import { useSession } from '../lib/backend'
import { errorWords } from '../lib/errorWords'
import { plural } from '../lib/format'
import { startAnalysis } from '../lib/start'
import { useApi } from '../lib/useApi'
import { useLate, useWait } from '../lib/waits'

// Refusals whose own title says more than "The analysis did not start".
const TITLED = ['active_run', 'run_cap', 'quota', 'files_gone']
const ACCEPT = '.pdf,.txt,application/pdf,text/plain'
const READING = 'Reading uploaded documents'
const UPLOAD_MS = 120_000

// The same file has the same content, whatever its name.
async function fileKey(file) {
  if (!window.crypto?.subtle) return `${file.name}/${file.size}/${file.lastModified}`
  const hash = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
  return [...new Uint8Array(hash)].map((b) => b.toString(16).padStart(2, '0')).join('')
}

// Why a file can't be added, known before it is sent; '' when it can.
function refusal(file, maxMb) {
  if (!/\.(pdf|txt)$/i.test(file.name)) return 'It isn\u2019t a PDF or text file.'
  if (!file.size) return 'It is empty.'
  if (maxMb && file.size > maxMb * 1024 * 1024) return `It\u2019s larger than ${maxMb} MB.`
  return ''
}

// Why the server didn't take it.
function serverRefusal(error) {
  if (error.kind === 'error') return error.message.replace(/^Invalid file: /, '')
  const { title, text } = errorWords(error)
  return error.kind === 'no_text' ? text : `${title.replace('{edge}', 'edge')}. ${text}`
}

// One side's documents: add one or many at a time, by button or drop, and remove any. A
// file that can't be added never stops the others: each is named with the reason.
function Docs({ side, files, setFiles, busy, setBusy, maxMb, labelId, note }) {
  const input = useRef(null)
  const queue = useRef(Promise.resolve())
  const waiting = useRef(0)
  const [over, setOver] = useState(false)
  const [refused, setRefused] = useState([])
  const reading = useLate(busy, true) // a quick file is added without the reading view
  const noteId = `${side}-note`
  const now = useRef(files)
  now.current = files

  async function addOne(file) {
    const why = refusal(file, maxMb)
    if (why) return why
    try {
      const key = await fileKey(file)
      if (now.current.some((f) => f.key === key)) return ''
      const form = new FormData()
      form.append('side', side)
      form.append('file', file)
      const r = await api('/api/upload', { method: 'POST', form, timeout: UPLOAD_MS })
      const added = { key, id: r.upload_id, name: file.name, pages: r.read?.pages }
      setFiles((prev) => (prev.some((f) => f.key === key) ? prev : [...prev, added]))
      now.current = [...now.current, added] // the next file may come before a new render
      return ''
    } catch (e) {
      return e.kind ? serverRefusal(e) : 'It couldn\u2019t be opened.'
    }
  }

  // Files dropped while others are read wait for their turn.
  function add(list) {
    if (!waiting.current) setRefused([])
    waiting.current += 1
    setBusy(true)
    queue.current = queue.current.then(async () => {
      for (const file of list) {
        const why = await addOne(file)
        if (why) setRefused((prev) => [...prev, { name: file.name, why }])
      }
      waiting.current -= 1
      if (!waiting.current) setBusy(false)
    })
  }

  const choose = (Icon, words) => (
    <button type="button" className="btn btn-sm" onClick={() => input.current?.click()} aria-describedby={`${labelId} ${noteId}`}>
      <Icon size={20} />
      {words}
    </button>
  )
  return (
    <div>
      <div
        className={`drop${over ? ' over' : ''}`}
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setOver(false)
          if (e.dataTransfer.files?.length) add([...e.dataTransfer.files])
        }}
      >
        <input
          ref={input}
          id={`${side}-files`}
          type="file"
          accept={ACCEPT}
          multiple
          hidden
          onChange={(e) => {
            if (e.target.files?.length) add([...e.target.files])
            e.target.value = ''
          }}
        />
        {reading ? (
          <div className="reading" role="status">
            <span className="scan">
              <FileText size={44} />
            </span>
            <div>
              <p>{READING}</p>
              <span className="load-at" aria-hidden="true">
                <span className="load" />
              </span>
            </div>
          </div>
        ) : files.length ? (
          <div className="doc-list">
            <ul tabIndex={files.length > 6 ? 0 : undefined} aria-labelledby={labelId}>
              {files.map((f) => (
                <li key={f.key} className="pop">
                  <FileText size={20} />
                  <span className="doc-n wrap-any">{f.name}</span>
                  {f.pages > 0 && (
                    <span className="doc-pages">
                      {f.pages} {plural(f.pages, 'page')}
                    </span>
                  )}
                  <button type="button" className="rm" aria-label={`Remove ${f.name}`} title="Remove" onClick={() => setFiles((prev) => prev.filter((x) => x.key !== f.key))}>
                    <X size={18} />
                  </button>
                </li>
              ))}
            </ul>
            {choose(Plus, 'Add more files')}
          </div>
        ) : (
          <div className="doc-none">
            <span className="doc-i">
              <Files size={22} />
            </span>
            <p>
              <strong>Drop files here</strong>
              <span>PDF or text, one or many</span>
            </p>
            {choose(Upload, 'Choose files')}
          </div>
        )}
      </div>
      <div role="alert">
        {refused.length > 0 && (
          <ul className="refused">
            {refused.map((r, i) => (
              <li key={i}>
                <Status is="failed" size={20} />
                <span className="wrap-any">
                  <strong>{r.name} wasn&rsquo;t added.</strong> {r.why}
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>
      <p id={noteId} className="doc-tip">
        {note}
      </p>
    </div>
  )
}

const listWords = (names) => (names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : names[0])

function Handling({ settings, onClose }) {
  const { data, error, reload } = settings
  return (
    <>
      <div className="docs-h">
        <h2 id="hd-t">How documents are handled</h2>
        <button type="button" className="rm" aria-label="Close" onClick={onClose}>
          <X size={20} />
        </button>
      </div>
      {error ? (
        <ErrorState error={error} onRetry={reload} />
      ) : !data ? (
        <div style={{ minHeight: 300 }}>
          <Late on label="Loading how documents are handled" />
        </div>
      ) : (
        <dl className="docs-l">
          <div>
            <dt>Your files</dt>
            <dd>
              Used only for the analysis you add them to, and deleted after {data.retention_days} {plural(data.retention_days, 'day')}. Each new analysis needs its own files.
            </dd>
          </div>
          <div>
            <dt>Evidence</dt>
            <dd>
              The text <Edge /> read stays with the analysis, so every result can be traced to its source.
            </dd>
          </div>
          <div>
            <dt>AI models used</dt>
            <dd>{listWords(data.models)}.</dd>
          </div>
          <div>
            <dt>Confidential files</dt>
            <dd>
              Please leave these out. <Edge /> is an early version (MVP), and for now the documents you add may be used to train AI models.
            </dd>
          </div>
          <div>
            <dt>Files you can add</dt>
            <dd>PDF or text, up to {data.upload_mb} MB each. Scanned pages can&rsquo;t be read.</dd>
          </div>
        </dl>
      )}
    </>
  )
}

export default function New() {
  const { signedIn } = useSession()
  const navigate = useNavigate()
  // Starting a failed analysis again when its files are gone: both names, and why.
  const again = useLocation().state?.again
  const settings = useApi('/api/settings', { skip: !signedIn })
  const [company, setCompany] = useState(again?.company || '')
  const [companyFiles, setCompanyFiles] = useState([])
  const [companyBusy, setCompanyBusy] = useState(false)
  const [prospect, setProspect] = useState(again?.prospect || '')
  const [files, setFiles] = useState([])
  const [busy, setBusy] = useState(false)
  const [starting, setStarting] = useState(false)
  const [fail, setFail] = useState(again ? { kind: 'files_gone' } : null)
  const [help, setHelp] = useState(false)
  useWait(starting, { process: 'start', sub: `Handing ${prospect.trim()} to the agents.`, line: false })

  // A file dropped beside a box must not replace the page, and what was typed, with it.
  useEffect(() => {
    const keep = (e) => e.preventDefault()
    window.addEventListener('dragover', keep)
    window.addEventListener('drop', keep)
    return () => {
      window.removeEventListener('dragover', keep)
      window.removeEventListener('drop', keep)
    }
  }, [])

  if (!signedIn) {
    return (
      <main id="main" className="pad state-page">
        <StateBlock
          mark="info"
          title="Sign in to start an analysis"
          text="Starting an analysis and uploading documents need the access code."
          action={
            <Link to="/signin" state={{ from: '/new' }} className="btn btn-sm btn-dark">
              Sign in
            </Link>
          }
        />
      </main>
    )
  }

  const a = company.trim()
  const b = prospect.trim()
  const reading = companyBusy || busy
  const ready = a && companyFiles.length > 0 && b && !reading
  let status = `${a} to ${b}`
  if (!a || !companyFiles.length) status = 'Add your company name and at least one document'
  else if (!b) status = 'Add the prospect\u2019s name'
  else if (reading) status = READING

  async function start() {
    if (!ready || starting) return
    setStarting(true)
    setFail(null)
    try {
      const id = await startAnalysis({ org_name: b, principal_company_name: a, upload_ids: [...companyFiles, ...files].map((f) => f.id), actor: personName() }, b)
      navigate(`/runs/${encodeURIComponent(id)}`) // the button stays off until it opens
    } catch (e) {
      if (e.kind === 'files_gone') {
        setCompanyFiles([])
        setFiles([])
      }
      setFail(e)
      setStarting(false)
    }
  }

  const maxMb = settings.data?.upload_mb
  return (
    <main id="main" className="new-main">
      <div className="ncut" aria-hidden="true" />
      <div className="pad two">
        <h1 className="sr-only">New analysis</h1>
        <section className="new-col">
          <div>
            <h2 className="col-h">Your company</h2>
            <p className="col-s">The business that wants to sell</p>
          </div>
          <div>
            <label className="label" htmlFor="an">
              Company name
            </label>
            <input id="an" className="field" type="text" autoComplete="off" maxLength={200} placeholder={'Enter your company\u2019s name'} value={company} onChange={(e) => setCompany(e.target.value)} />
          </div>
          <div>
            <p id="al" className="label">
              Company documents
            </p>
            <Docs
              side="company"
              files={companyFiles}
              setFiles={setCompanyFiles}
              busy={companyBusy}
              setBusy={setCompanyBusy}
              maxMb={maxMb}
              labelId="al"
              note="The more you share, the stronger the compatibility audit. Include your company profile, product catalogue, certifications and case studies."
            />
          </div>
        </section>
        <section className="new-col">
          <div>
            <h2 className="col-h">Prospect</h2>
            <p className="col-s">Who you want to win as a client</p>
          </div>
          <div>
            <label className="label" htmlFor="bn">
              Company name
            </label>
            <input id="bn" className="field" type="text" autoComplete="off" maxLength={200} placeholder="Enter the company you want to win" value={prospect} onChange={(e) => setProspect(e.target.value)} />
          </div>
          <div>
            <p id="bl" className="label">
              Prospect documents <span className="opt-l">(optional)</span>
            </p>
            <Docs
              side="prospect"
              files={files}
              setFiles={setFiles}
              busy={busy}
              setBusy={setBusy}
              maxMb={maxMb}
              labelId="bl"
              note={'Add anything they\u2019ve shared with you, such as a tender, supplier policy or requirements brief, to check your fit against their own terms.'}
            />
          </div>
        </section>
      </div>
      {fail && (
        <div className="pad new-fail" role="alert">
          <StateBlock
            {...errorWords(fail)}
            {...(TITLED.includes(fail.kind) ? null : { title: 'The analysis did not start' })}
            action={
              fail.kind === 'active_run' && fail.body?.run_id ? (
                <Link to={`/runs/${encodeURIComponent(fail.body.run_id)}`} className="btn btn-sm">
                  Watch it
                </Link>
              ) : null
            }
          />
        </div>
      )}
      <div className="pad startbar">
        <p aria-live="polite" className="wrap-any">
          {status}
        </p>
        <div>
          <button type="button" className="linkbtn" aria-haspopup="dialog" onClick={() => setHelp(true)}>
            How documents are handled
          </button>
          <BusyButton className="btn btn-start" disabled={!ready} busy={starting} after={ArrowRight} onClick={start}>
            Start analysis
          </BusyButton>
        </div>
      </div>
      <Dialog open={help} onClose={() => setHelp(false)} labelledBy="hd-t" className="docs-dlg">
        <Handling settings={settings} onClose={() => setHelp(false)} />
      </Dialog>
    </main>
  )
}
