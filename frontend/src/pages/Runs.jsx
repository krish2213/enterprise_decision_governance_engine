import { ArrowRight, Plus, RotateCcwClock } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom'

import Edge from '../components/Edge'
import PageFailure from '../components/PageFailure'
import PastAnalyses, { pastLinkId } from '../components/PastAnalyses'
import { StateBlock } from '../components/States'
import Status from '../components/Status'
import { useSession } from '../lib/backend'
import { percent, sentence, shortDate } from '../lib/format'
import { checkWords } from '../lib/plain'
import { ACTIVE, DECIDED, NOT_RECORDED, whyWords } from '../lib/runWords'
import { usePaged } from '../lib/usePaged'

const PAGE = 10
const CONTROLS_MIN = 6 // fewer prospects than this: no search or filters (the server agrees)
const FILTERS = [
  ['waiting', 'Waiting for you'],
  ['decided', 'Decided'],
  ['all', 'All'],
]

// A newer analysis that has no result: running, or it couldn't be completed.
// Under a finished result it says which analysis it means, so it isn't read as that result.
function NewerLine({ run, underResult }) {
  const running = ACTIVE.includes(run.status)
  const when = shortDate(run.created_at)
  let words = running ? 'Analysis in progress' : 'The analysis couldn\u2019t be completed'
  if (underResult) words = running ? 'A newer analysis is in progress.' : `A newer analysis${when ? `, ${when},` : ''} couldn\u2019t be completed.`
  return (
    <p className="newer">
      <Status is={running ? 'running' : 'failed'} size={20} />
      <span>{words}</span>
      <Link to={`/runs/${encodeURIComponent(run.run_id)}`}>{running ? 'Watch it' : 'See what happened'}</Link>
    </p>
  )
}

function Strength({ strength }) {
  const scored = strength?.percent != null
  return (
    <div>
      <p className="k">Evidence strength</p>
      <p className="big">{scored ? percent(strength) : 'Not scored'}</p>
      <p className="s">
        {scored
          ? `${strength.confirmed} of ${strength.total} claims confirmed`
          : // The saved reason; on this page an analysis is never called a run.
            checkWords(strength?.reason || NOT_RECORDED).replace(/^The run was/, 'The analysis was')}
      </p>
    </div>
  )
}

function Prospect({ prospect, latest, newer, signedIn, onPast }) {
  const headingId = `p-${encodeURIComponent((latest || newer).run_id)}`
  const to = latest && `/runs/${encodeURIComponent(latest.run_id)}`
  const waiting = latest?.status === 'awaiting_approval'
  const unsynced = latest?.status === 'approved' && signedIn
  const words = DECIDED.includes(latest?.status) && latest.words
  return (
    <section className="pros" aria-labelledby={headingId}>
      <div className="ph">
        <h2 id={headingId} className="wrap-any">
          {prospect.name} {prospect.for && <span className="ph-for">for {prospect.for}</span>}
        </h2>
        {latest && (
          <div className="ph-btns">
            <Link to={to} className="btn btn-sm">
              See the proof
            </Link>
            {waiting && signedIn && (
              <Link to={`${to}/decision`} className="btn btn-sm btn-dark">
                Decide
                <ArrowRight size={18} />
              </Link>
            )}
            {!waiting && (
              <Link to={`${to}/decision`} className={`btn btn-sm${unsynced ? ' btn-dark' : ''}`}>
                {unsynced ? 'Sync to Zoho CRM' : 'See the decision'}
                {unsynced && <ArrowRight size={18} />}
              </Link>
            )}
          </div>
        )}
      </div>
      {latest && (
        <div className="trio">
          <div className="trio-o">
            <p className="k">
              <Edge /> recommends
            </p>
            <p className="big">{latest.outcome ? sentence(latest.outcome) : NOT_RECORDED}</p>
            {(latest.outcome_meaning || latest.rubric_label) && <p className="s">{latest.outcome_meaning || sentence(latest.rubric_label)}</p>}
          </div>
          <div>
            <p className="k">Why</p>
            <p className="why-t wrap-any">{whyWords(latest) || NOT_RECORDED}</p>
          </div>
          <Strength strength={latest.evidence_strength} />
        </div>
      )}
      {newer && <NewerLine run={newer} underResult={Boolean(latest)} />}
      {(latest || prospect.run_count > 1) && (
        <div className="pros-foot">
          {prospect.run_count > 1 && (
            <button type="button" id={pastLinkId(prospect.name, prospect.for)} className="linkbtn past-link" onClick={() => onPast(prospect)}>
              <RotateCcwClock size={18} />
              <span>See past analyses</span>
            </button>
          )}
          {latest && (
            <ul className="pros-when">
              {words && <li>Final decision: {words.decision.text}</li>}
              {words && <li>Zoho CRM: {words.zoho.title.toLowerCase()}</li>}
              <li>Last analysed {shortDate(latest.created_at) || 'on a date not recorded'}</li>
            </ul>
          )}
        </div>
      )}
    </section>
  )
}

// The prospects of every loaded page, in order, each with its latest finished analysis and
// a newer one without a result (either can be missing, never both).
function prospectsOf(bodies) {
  return bodies.flatMap((b) => {
    const byId = new Map(b.runs.map((r) => [r.run_id, r]))
    return b.prospects
      .map((p) => ({ prospect: p, latest: byId.get(p.latest_run_id), newer: byId.get(p.newer_run_id) }))
      .filter((p) => p.latest || p.newer)
  })
}

function Controls({ text, onText, filter, counts, onFilter }) {
  return (
    <div className="rc">
      <div className="rc-q">
        <label className="label" htmlFor="rq">
          Search by company name
        </label>
        <input id="rq" className="field" type="search" autoComplete="off" value={text} onChange={(e) => onText(e.target.value)} />
      </div>
      <div className="chips" role="group" aria-label="Show">
        {FILTERS.map(([k, label]) => (
          <button key={k} type="button" className={`chip${filter === k ? ' on' : ''}`} aria-pressed={filter === k} onClick={() => onFilter(k)}>
            {label} <span className="num">{counts?.[k] ?? 0}</span>
          </button>
        ))}
      </div>
    </div>
  )
}

export default function Runs() {
  const { signedIn } = useSession()
  const [params, setParams] = useSearchParams()
  const navigate = useNavigate()
  const location = useLocation()
  const q = params.get('q') || ''
  const chosen = params.get('show') || ''
  const panel = params.get('panel')
  const panelFor = params.get('for') || ''
  const shown = Math.max(PAGE, Math.min(100, Number(params.get('n')) || PAGE))
  // keep: the search box and the filters stay put (and focused) while the next list loads.
  const list = usePaged(`/api/runs?filter=${chosen || 'default'}${q ? `&q=${encodeURIComponent(q)}` : ''}`, { first: shown, step: PAGE, keep: true })
  const head = list.head
  const items = prospectsOf(list.bodies)
  const readOnly = head ? head.read_only : !signedIn
  const badZohoLink = params.get('crm') === 'invalid_state'
  const controls = (head?.overall?.all ?? 0) >= CONTROLS_MIN

  // The search box follows the address (Back), and the address follows the box after a
  // short pause, without adding a history entry per key.
  const [text, setText] = useState(q)
  const sent = useRef(q) // what the box itself put in the address: never typed over
  useEffect(() => {
    if (q !== sent.current) setText(q)
    sent.current = q
  }, [q])
  useEffect(() => {
    if (text.trim() === q) return undefined
    const t = setTimeout(() => {
      sent.current = text.trim()
      update({ q: text.trim() || null, n: null })
    }, 300)
    return () => clearTimeout(t)
  }, [text])

  function update(changes, { push = false, state } = {}) {
    const next = new URLSearchParams(params)
    for (const [k, v] of Object.entries(changes)) {
      if (v == null || v === '') next.delete(k)
      else next.set(k, String(v))
    }
    setParams(next, { replace: !push, state })
  }

  const loaded = items.filter((i) => !i.prospect.pinned).length
  useEffect(() => {
    if (loaded > PAGE && loaded !== shown) update({ n: loaded })
  }, [loaded])

  const openPanel = (p) => update({ panel: p.name, for: p.for }, { push: true, state: { panel: true } })
  const closePanel = () => {
    if (location.state?.panel) navigate(-1)
    else update({ panel: null, for: null })
  }

  const filter = head?.filter || chosen || 'all'
  const empty = head && !items.length

  if (list.error) {
    return (
      <main id="main">
        <PageFailure error={list.error} onRetry={list.reload} />
      </main>
    )
  }

  return (
    <main id="main" className="pad pros-page">
      <div className="runs-head">
        <h1>{readOnly ? 'Sample analyses' : 'Prospects'}</h1>
        {signedIn && (
          <Link to="/new" className="btn btn-orange">
            <Plus size={20} />
            New analysis
          </Link>
        )}
      </div>
      {badZohoLink && (
        <p className="notice" role="status">
          <Status is="info" size={24} />
          <span>That Zoho sign-in link was not valid or was already used. Nothing was sent. Open the analysis to connect again.</span>
        </p>
      )}
      {head && readOnly && (
        <p className="notice">
          <Status is="info" size={24} />
          <span>
            You are viewing analyses the owner made public, read-only. <Link to="/signin">Sign in</Link> to start analyses and make decisions.
          </span>
        </p>
      )}
      {controls && <Controls text={text} onText={setText} filter={filter} counts={head?.counts} onFilter={(k) => update({ show: k, n: null })} />}
      {list.loading && !head && (
        <div aria-busy="true" aria-label="Loading analyses">
          {[0, 1].map((i) => (
            <section key={i} className="pros">
              <div className="skel" style={{ width: '30%', height: 32 }} />
              <div className="trio">
                {[0, 1, 2].map((c) => (
                  <div key={c} style={{ height: 110 }} />
                ))}
              </div>
            </section>
          ))}
        </div>
      )}
      {empty && (head.overall?.all ?? 0) === 0 && (
        <StateBlock
          mark="waiting"
          title={readOnly ? 'No sample analyses yet' : 'No analyses yet'}
          text={readOnly ? 'The owner has not made any analysis public.' : 'Start an analysis to see a prospect here.'}
          action={
            signedIn ? (
              <Link to="/new" className="btn btn-sm">
                <Plus size={20} />
                New analysis
              </Link>
            ) : null
          }
        />
      )}
      {empty && (head.overall?.all ?? 0) > 0 && (
        <StateBlock
          mark="notConfirmed"
          title="No prospect matches"
          text={q ? `No company name contains \u201c${q}\u201d here.` : 'No prospect is in this group.'}
          action={
            <button type="button" className="btn btn-sm" onClick={() => update({ q: null, show: 'all', n: null })}>
              Show all prospects
            </button>
          }
        />
      )}
      <div aria-busy={Boolean(head) && list.loading}>
        {items.map((i) => (
          <Prospect key={i.prospect.key} {...i} signedIn={signedIn} onPast={openPanel} />
        ))}
      </div>
      {list.moreError && (
        <p className="error-text" role="alert">
          The next prospects did not load. Try again.
        </p>
      )}
      {list.hasMore && (
        <button type="button" className="btn" style={{ marginTop: 8 }} onClick={list.more} disabled={list.loadingMore || list.loading}>
          {list.loadingMore ? 'Loading' : 'Show more prospects'}
        </button>
      )}
      {panel && <PastAnalyses key={pastLinkId(panel, panelFor)} name={panel} seller={panelFor} signedIn={signedIn} onClose={closePanel} />}
    </main>
  )
}
