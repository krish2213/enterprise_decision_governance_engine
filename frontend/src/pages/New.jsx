import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'

import Dialog from '../components/Dialog'
import { Icon, Proven } from '../components/Icon'
import Loading from '../components/Loading'
import { ErrorState, StateBlock } from '../components/States'
import { api, friendlyMessage, personName } from '../lib/api'
import { useSession } from '../lib/backend'
import { longDate, plural } from '../lib/format'
import { useApi } from '../lib/useApi'

const ACCEPT = '.pdf,.txt,application/pdf,text/plain'

function readLine(read) {
  if (!read) return 'Text read'
  const parts = []
  if (read.pages) parts.push(`${read.pages} ${plural(read.pages, 'page')}`)
  if (read.characters != null) parts.push(`${Number(read.characters).toLocaleString('en-GB')} characters of text`)
  return parts.join(', ') || 'Text read'
}

// A drop area: a button to choose files, or drop them; busy while reading.
function DropArea({ id, describedBy, busy, busyName, multiple, onFiles, empty, children }) {
  const input = useRef(null)
  const [over, setOver] = useState(false)
  return (
    <div
      className={`drop${empty ? ' empty' : ''}${over ? ' over' : ''}`}
      onDragOver={(e) => {
        e.preventDefault()
        setOver(true)
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault()
        setOver(false)
        if (!busy && e.dataTransfer.files?.length) onFiles([...e.dataTransfer.files])
      }}
    >
      <input
        ref={input}
        id={id}
        type="file"
        accept={ACCEPT}
        multiple={multiple}
        hidden
        onChange={(e) => {
          if (e.target.files?.length) onFiles([...e.target.files])
          e.target.value = ''
        }}
      />
      {busy ? (
        <div style={{ position: 'relative', display: 'flex', alignItems: 'center', gap: 16, width: '100%' }} role="status">
          <span className="scan" style={{ position: 'relative', overflow: 'hidden', display: 'block' }}>
            <Icon name="doc" size={40} width={1.5} />
          </span>
          <div style={{ flex: 1 }}>
            <p style={{ fontWeight: 600 }}>Reading {busyName}</p>
            <span aria-hidden="true" style={{ display: 'block', height: 4, marginTop: 10, background: '#DCE0EA' }}>
              <span className="load" style={{ display: 'block', height: 4, background: 'var(--orange)' }} />
            </span>
          </div>
        </div>
      ) : (
        children(() => input.current?.click(), describedBy)
      )}
    </div>
  )
}

function Chooser({ pick, describedBy, text = 'Choose a file' }) {
  return (
    <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '12px 18px' }}>
      <button type="button" className="btn btn-sm" onClick={pick} aria-describedby={describedBy}>
        <Icon name="upload" />
        {text}
      </button>
      <p className="muted">or drop it here. PDF or text.</p>
    </div>
  )
}

function CompanyDocs({ docs, loading, error, reload, onReplaced }) {
  const [pending, setPending] = useState(null) // files waiting for the confirm
  const [busy, setBusy] = useState(false)
  const [fail, setFail] = useState(null)

  async function replace() {
    const files = pending
    setPending(null)
    setBusy(true)
    setFail(null)
    const form = new FormData()
    for (const f of files) form.append('files', f)
    try {
      await api('/api/principal/documents', { method: 'PUT', form })
      onReplaced()
    } catch (e) {
      setFail(e)
    } finally {
      setBusy(false)
    }
  }

  if (error) return <ErrorState error={error} onRetry={reload} />
  const list = docs || []
  return (
    <>
      <DropArea
        id="a-file"
        describedBy="al"
        multiple
        busy={busy || (loading && !docs)}
        busyName={busy ? (pending?.[0]?.name || 'your documents') : 'the stored documents'}
        empty={!list.length}
        onFiles={(files) => setPending(files)}
      >
        {(pick, describedBy) =>
          list.length ? (
            <div className="pop doc-list">
              <ul>
                {list.map((d) => (
                  <li key={d.filename}>
                    <Icon name="doc" size={28} width={1.6} />
                    <div style={{ minWidth: 0 }}>
                      <p className="wrap-any" style={{ fontWeight: 600 }}>
                        {d.filename}
                      </p>
                      <p className="muted" style={{ fontSize: 15 }}>
                        {d.chunks} {plural(d.chunks, 'passage')} stored
                        {d.added_at ? `, added ${longDate(d.added_at)}` : ''}
                      </p>
                    </div>
                  </li>
                ))}
              </ul>
              <button type="button" className="btn btn-sm" onClick={pick} aria-describedby={describedBy}>
                <Icon name="replace" />
                Replace
              </button>
            </div>
          ) : (
            <Chooser pick={pick} describedBy={describedBy} />
          )
        }
      </DropArea>
      {fail && (
        <p className="error-text" role="alert">
          {friendlyMessage(fail)}
        </p>
      )}
      <Dialog open={Boolean(pending)} onClose={() => setPending(null)} labelledBy="rep-t">
        <div className="dlg-body">
          <h2 id="rep-t" style={{ fontSize: 24, fontWeight: 600 }}>
            {list.length ? 'Replace your company documents?' : 'Add these documents?'}
          </h2>
          <p className="body" style={{ marginTop: 10 }}>
            {list.length
              ? `The ${list.length} stored ${plural(list.length, 'document')} will be replaced by ${pending?.length || 0} new ${plural(pending?.length || 0, 'file')}. Every new analysis reads the new ones. Past runs keep the text they read.`
              : 'Every new analysis will read them.'}
          </p>
          <ul style={{ margin: '14px 0 0', paddingLeft: 18 }}>
            {(pending || []).map((f) => (
              <li key={f.name} className="wrap-any">
                {f.name}
              </li>
            ))}
          </ul>
          <div style={{ display: 'flex', gap: 12, marginTop: 24, flexWrap: 'wrap' }}>
            <button type="button" className="btn btn-dark" onClick={replace}>
              {list.length ? 'Replace documents' : 'Add documents'}
            </button>
            <button type="button" className="btn" onClick={() => setPending(null)}>
              Cancel
            </button>
          </div>
        </div>
      </Dialog>
    </>
  )
}

function ProspectDocs({ files, setFiles }) {
  const [busy, setBusy] = useState(null)
  const [fail, setFail] = useState(null)
  async function upload(list) {
    setFail(null)
    for (const f of list) {
      setBusy(f.name)
      const form = new FormData()
      form.append('file', f)
      try {
        const r = await api('/api/upload/client', { method: 'POST', form })
        setFiles((prev) => [...prev, { id: r.upload_id, name: r.filename, read: r.read }])
      } catch (e) {
        setFail({ name: f.name, error: e })
        break
      }
    }
    setBusy(null)
  }
  return (
    <>
      <DropArea id="b-file" describedBy="bl" multiple busy={Boolean(busy)} busyName={busy} empty={!files.length} onFiles={upload}>
        {(pick, describedBy) =>
          files.length ? (
            <div className="pop doc-list">
              <ul>
                {files.map((f) => (
                  <li key={f.id}>
                    <Proven size={28} />
                    <div style={{ minWidth: 0, flex: 1 }}>
                      <p className="wrap-any" style={{ fontWeight: 600 }}>
                        {f.name}
                      </p>
                      <p className="muted" style={{ fontSize: 15 }}>
                        {readLine(f.read)}
                      </p>
                    </div>
                    <button
                      type="button"
                      className="btn btn-sm"
                      aria-label={`Remove ${f.name}`}
                      onClick={() => setFiles((prev) => prev.filter((x) => x.id !== f.id))}
                    >
                      <Icon name="trash" />
                      Remove
                    </button>
                  </li>
                ))}
              </ul>
              <button type="button" className="btn btn-sm" onClick={pick} aria-describedby={describedBy}>
                <Icon name="upload" />
                Add another
              </button>
            </div>
          ) : (
            <Chooser pick={pick} describedBy={describedBy} />
          )
        }
      </DropArea>
      {fail && (
        <div style={{ marginTop: 12 }}>
          <StateBlock
            mark="fail"
            title={fail.error.kind === 'no_text' ? 'This file has no readable text' : `${fail.name} was not added`}
            text={friendlyMessage(fail.error)}
          />
        </div>
      )}
    </>
  )
}

export function Handling() {
  return (
    <div className="dlg-body">
      <h2 id="hd-t" style={{ fontSize: 24, fontWeight: 600 }}>
        How documents are handled
      </h2>
      <ul className="handling">
        <li>PDF with selectable text, or a plain text file. The server sets a size limit (5 MB unless the owner changed it). A scanned image has no text and is refused.</li>
        <li>Your company documents are stored on the server and read by every new analysis until you replace them. Each run keeps its own copy of the text it read.</li>
        <li>Prospect documents are used by this analysis only. They are kept with the run and deleted under the server&rsquo;s retention period (7 days unless the owner changed it).</li>
        <li>Passages from your documents are sent to the language model (Gemini) to find needs and services, and quoted passages may be checked by a second model (Groq). The Researcher never sees prospect documents.</li>
        <li>Runs are private unless the owner marks one as a public sample. Keys and the access code are never sent to a model.</li>
      </ul>
    </div>
  )
}

export default function New() {
  const { signedIn } = useSession()
  const navigate = useNavigate()
  const docs = useApi('/api/principal/documents', { skip: !signedIn })
  const runs = useApi('/api/runs?limit=1', { skip: !signedIn })
  const [company, setCompany] = useState('')
  const [touched, setTouched] = useState(false)
  const [prospect, setProspect] = useState('')
  const [files, setFiles] = useState([])
  const [starting, setStarting] = useState(false)
  const [fail, setFail] = useState(null)
  const [help, setHelp] = useState(false)

  // Default "your company" to the seller name of the latest run; editable.
  useEffect(() => {
    if (touched || company) return
    const latest = runs.data?.runs?.find((r) => r.principal_name)
    if (latest) setCompany(latest.principal_name)
  }, [runs.data, touched, company])

  if (!signedIn) {
    return (
      <main id="main" className="pad state-page">
        <StateBlock
          mark="alert"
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
  if (starting) return <Loading process="start" sub={`Handing ${prospect.trim()} to the agents.`} />

  const hasDocs = Boolean(docs.data?.documents?.length)
  const a = company.trim()
  const b = prospect.trim()
  const ready = a && hasDocs && b
  const status = ready
    ? `${a} to ${b}`
    : !a || !hasDocs
      ? 'Add your company name and at least one document'
      : 'Add the prospect\u2019s name'

  async function start() {
    if (!ready || starting) return
    setStarting(true)
    setFail(null)
    try {
      const r = await api('/api/run', {
        method: 'POST',
        body: { org_name: b, principal_company_name: a, upload_ids: files.map((f) => f.id), actor: personName() },
      })
      navigate(`/runs/${encodeURIComponent(r.run_id)}`)
    } catch (e) {
      setFail(e)
      setStarting(false)
    }
  }

  return (
    <main id="main" className="new-main">
      <div className="ncut" aria-hidden="true" />
      <div className="pad two">
        <h1 className="sr-only">New analysis</h1>
        <section className="new-col">
          <div>
            <h2 className="col-h">Your company</h2>
            <p className="body" style={{ marginTop: 8, fontSize: 17 }}>
              Used for every analysis
            </p>
          </div>
          <div>
            <label className="label" htmlFor="an">
              Company name
            </label>
            <input
              id="an"
              className="field"
              type="text"
              maxLength={200}
              value={company}
              onChange={(e) => {
                setTouched(true)
                setCompany(e.target.value)
              }}
            />
          </div>
          <div>
            <p id="al" className="label">
              Company documents
            </p>
            <CompanyDocs
              docs={docs.data?.documents}
              loading={docs.loading}
              error={docs.error}
              reload={docs.reload}
              onReplaced={docs.reload}
            />
          </div>
        </section>
        <section className="new-col">
          <div>
            <h2 className="col-h">Prospect</h2>
            <p className="body" style={{ marginTop: 8, fontSize: 17 }}>
              Who you want to win as a client
            </p>
          </div>
          <div>
            <label className="label" htmlFor="bn">
              Company name
            </label>
            <input id="bn" className="field" type="text" maxLength={200} value={prospect} onChange={(e) => setProspect(e.target.value)} />
          </div>
          <div>
            <p id="bl" className="label">
              Prospect documents <span style={{ fontWeight: 400, color: 'var(--muted)' }}>(optional)</span>
            </p>
            <ProspectDocs files={files} setFiles={setFiles} />
          </div>
        </section>
      </div>
      {fail && (
        <div className="pad" style={{ position: 'relative', paddingBottom: 24 }}>
          <StateBlock
            mark={fail.kind === 'active_run' ? 'running' : 'fail'}
            title={
              fail.kind === 'active_run'
                ? 'Another analysis is running'
                : fail.kind === 'run_cap' || fail.kind === 'quota'
                  ? 'Today\u2019s free limit is used up'
                  : 'The analysis did not start'
            }
            text={friendlyMessage(fail)}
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
        <p aria-live="polite" style={{ fontSize: 19, fontWeight: 500 }} className="wrap-any">
          {status}
        </p>
        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: '14px 28px' }}>
          <button type="button" className="linkbtn" style={{ color: '#fff', fontSize: 15 }} onClick={() => setHelp(true)}>
            How documents are handled
          </button>
          <button type="button" className="btn btn-start" disabled={!ready} onClick={start}>
            Start analysis
            <Icon name="arrow" />
          </button>
        </div>
      </div>
      <Dialog open={help} onClose={() => setHelp(false)} labelledBy="hd-t">
        <Handling />
        <div className="dlg-body" style={{ paddingTop: 0 }}>
          <button type="button" className="btn btn-dark" onClick={() => setHelp(false)}>
            Close
          </button>
        </div>
      </Dialog>
    </main>
  )
}
