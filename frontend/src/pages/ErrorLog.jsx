import { Download } from 'lucide-react'
import { Link } from 'react-router-dom'

import Loading from '../components/Loading'
import PageFailure from '../components/PageFailure'
import { longDate, shortDate } from '../lib/format'
import { useApi } from '../lib/useApi'

// The error log as a page laid out for A4 print: "Download PDF" opens the browser's print
// dialog, where "Save as PDF" makes the file. Safe rows only: time, stage, agent, type and
// message. No code, keys or document text.
function ErrorRows({ rows }) {
  if (!rows.length) return <p className="muted">No errors were recorded.</p>
  return (
    <ol className="errlog">
      {rows.map((r, i) => (
        <li key={i}>
          <p className="num muted">
            {shortDate(r.timestamp)}
            {r.stage ? ` \u00b7 ${r.stage}` : ''}
            {r.agent ? ` \u00b7 ${r.agent}` : ''}
          </p>
          <p className="wrap-any">
            {r.error_type ? `${r.error_type}: ` : ''}
            {r.message}
          </p>
        </li>
      ))}
    </ol>
  )
}

// A string for a CSS `content` value: quotes, backslashes and line breaks escaped.
const cssString = (t) => `"${String(t || '').replace(/[<>]/g, '').replace(/[\\"]/g, '\\$&').replace(/[\r\n]+/g, ' ')}"`

function PrintSetup({ footer }) {
  return (
    <style>{`@media print { @page { @bottom-left { content: ${cssString(footer)}; } } }`}</style>
  )
}

function Toolbar({ back, label }) {
  return (
    <div className="pad doc-bar no-print">
      <Link to={back}>{label}</Link>
      <button type="button" className="btn btn-orange" onClick={() => window.print()}>
        <Download size={20} />
        Download PDF
      </button>
    </div>
  )
}

export default function ErrorLogPage({ runId }) {
  const id = encodeURIComponent(runId)
  const run = useApi(`/api/runs/${id}`)
  const log = useApi(`/api/runs/${id}/errors`)
  const error = run.error || log.error
  const again = () => {
    if (run.error) run.reload()
    if (log.error) log.reload()
  }
  if (error) return <PageFailure error={error} onRetry={again} />
  if (!run.data || !log.data) return <Loading process="report" title="Preparing the error log" sub="Setting out what went wrong, without any code or keys." run={run.data} />
  const r = run.data
  const footer = `Error log: ${r.org_name}, run ${String(r.run_id).slice(0, 8)}`
  return (
    <>
      <PrintSetup footer={footer} />
      <Toolbar back={`/runs/${id}`} label="Back to the result" />
      <article className="doc">
        <header className="doc-head">
          <img src="/brand/edge-logo-light.svg" alt="edge" style={{ height: 40, width: 'auto' }} />
          <p>{longDate(new Date().toISOString())}</p>
        </header>
        <p className="doc-kicker">Error log</p>
        <h1 className="doc-h1 wrap-any">{r.org_name}</h1>
        <p className="doc-p">Each error with its time, step and a safe message. Code, keys and document text are never included.</p>
        <ErrorRows rows={log.data.errors || []} />
        <p className="doc-foot no-screen-print">{footer}</p>
      </article>
    </>
  )
}
