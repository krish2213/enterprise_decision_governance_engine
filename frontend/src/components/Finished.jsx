import { Download, ExternalLink, Mails } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'

import { api } from '../lib/api'
import { useSession } from '../lib/backend'
import { safeUrl } from '../lib/format'
import { useApi } from '../lib/useApi'
import { withEdge } from './Edge'
import EmailDrafts from './EmailDrafts'
import { TryAgain } from './States'
import Status from './Status'
import { BusyButton } from './Wait'
import ZohoLogo from './ZohoLogo'

// Finished (design: 08 to 08e): what was decided and what happened with it. Every row and
// headline comes from the server's saved data (run.finished).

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
    <BusyButton small busy={state === 'busy'} icon={Download} className="btn btn-orange btn-lg" onClick={download}>
      Download PDF
    </BusyButton>
  )
}

function Drafts({ run }) {
  const [open, setOpen] = useState(false)
  const [asked, setAsked] = useState(false)
  const outreach = useApi(`/api/runs/${encodeURIComponent(run.run_id)}/outreach`, { skip: !asked })
  return (
    <>
      <button
        type="button"
        className="btn btn-lg"
        onClick={() => {
          setAsked(true)
          setOpen(true)
        }}
      >
        <Mails size={19} />
        View email drafts
      </button>
      <EmailDrafts open={open} onClose={() => setOpen(false)} org={run.org_name} outreach={outreach} />
    </>
  )
}

export default function Finished({ run }) {
  const { signedIn } = useSession()
  const f = run.finished
  const link = safeUrl(run.final?.crm?.lead?.link)
  return (
    <div className="pad ask v3 fin">
      <section>
        <div className="fin-z">
          <ZohoLogo width={168} height={68} />
          <p>
            <Status is={f.sent ? 'confirmed' : 'skipped'} size={26} />
            {f.state}
          </p>
        </div>
        {f.line && <p className="fin-l wrap-any">{f.line}</p>}
        <dl className="kv">
          {f.rows.map((r) => (
            <div key={r.label}>
              <dt>{withEdge(r.label)}</dt>
              <dd className="wrap-any">{r.text}</dd>
            </div>
          ))}
        </dl>
        {(link || f.drafts) && (
          <div className="fin-b">
            {link && (
              <a className="btn btn-lg" href={link} target="_blank" rel="noopener noreferrer">
                <ExternalLink size={20} />
                Open the lead in Zoho
              </a>
            )}
            {f.drafts && <Drafts run={run} />}
          </div>
        )}
      </section>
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
          <h2>Final report</h2>
          <p>{f.report}</p>
          {signedIn ? (
            <DownloadReport id={encodeURIComponent(run.run_id)} />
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
