import { ArrowDown, ArrowRight, Info, LoaderCircle } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'

import SidePanel from './SidePanel'
import { ErrorState } from './States'
import Status from './Status'
import { BusyButton, Late } from './Wait'
import { percent, sentence, shortDate } from '../lib/format'
import { ACTIVE, DECIDED, NOT_RECORDED, whyWords } from '../lib/runWords'
import { usePaged } from '../lib/usePaged'
import { useLate } from '../lib/waits'

const STEP = 20
const MOVE_MS = 320
const saveKey = (key) => `edge-panel:${key}`

// The link on the Prospects page that opens this panel, whatever the names' case or spaces.
export const pastLinkId = (name, seller) =>
  `past-${[name, seller].map((n) => encodeURIComponent(String(n || '').trim().replace(/\s+/g, ' ').toLowerCase())).join('/')}`

function readSaved(key) {
  try {
    return JSON.parse(sessionStorage.getItem(saveKey(key)) || 'null')
  } catch {
    return null
  }
}

// The mark and the title of one analysis.
function cardHead(run) {
  if (ACTIVE.includes(run.status)) return ['running', 'Analysis in progress']
  if (run.status === 'failed') return ['failed', 'The analysis couldn\u2019t be completed']
  if (!run.outcome) return ['notConfirmed', 'Outcome not recorded']
  return [run.outcome === 'Insufficient Evidence' ? 'notConfirmed' : 'confirmed', sentence(run.outcome)]
}

// What the arrow does, or null when there is nothing to decide or to see.
function decideWords(run) {
  if (run.status === 'awaiting_approval') return 'Make a decision'
  if (run.status === 'approved') return 'Sync to Zoho CRM'
  return DECIDED.includes(run.status) ? 'See the decision' : null
}

function Card({ run, signedIn, onOpen }) {
  const [mark, title] = cardHead(run)
  const when = shortDate(run.created_at) || 'Date not recorded'
  const finished = run.status === 'awaiting_approval' || DECIDED.includes(run.status)
  const to = `/runs/${encodeURIComponent(run.run_id)}`
  const decide = signedIn && decideWords(run)
  return (
    <li className="pc" data-id={run.run_id}>
      <span className="pc-m">
        <Status is={mark} size={22} />
      </span>
      <div className="pc-b">
        <Link className="pt" to={to} onClick={onOpen}>
          {title}
        </Link>
        <p className="pc-d">{when}</p>
        {finished && (
          <>
            <p className="pc-w wrap-any">{whyWords(run) || NOT_RECORDED}</p>
            <p className="pc-d pc-e">
              Evidence strength <b>{percent(run.evidence_strength) || 'not scored'}</b>
            </p>
            {DECIDED.includes(run.status) && (
              <p className="pc-d pc-e">
                Final decision <b>{run.words.decision.text}</b>, Zoho CRM <b>{run.words.zoho.title.toLowerCase()}</b>
              </p>
            )}
          </>
        )}
      </div>
      {decide && (
        <Link className="go2" to={`${to}/decision`} aria-label={`${decide}, ${when} analysis`} title={decide} onClick={onOpen}>
          <ArrowRight size={19} />
        </Link>
      )}
    </li>
  )
}

// After the list changes order, each card moves from where it was; new ones fade in. At
// once with reduced motion.
function useMoves(list, order) {
  const was = useRef({ order, tops: new Map() })
  useLayoutEffect(() => {
    const cards = [...(list.current?.children || [])]
    const tops = new Map(cards.map((c) => [c.dataset.id, c.offsetTop]))
    const before = was.current
    if (before.order !== order && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
      for (const c of cards) {
        const from = before.tops.get(c.dataset.id)
        const start = from == null ? { opacity: 0 } : { transform: `translateY(${from - c.offsetTop}px)` }
        c.animate([start, { opacity: 1, transform: 'none' }], { duration: MOVE_MS, easing: 'cubic-bezier(.3,0,.1,1)' })
      }
    }
    was.current = { order, tops }
  })
}

function WhyDiffer() {
  const [open, setOpen] = useState(false)
  const box = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const outside = (e) => {
      if (!box.current?.contains(e.target)) setOpen(false)
    }
    // Escape closes the note first, then the panel.
    const key = (e) => {
      if (e.key !== 'Escape') return
      e.preventDefault()
      setOpen(false)
    }
    document.addEventListener('pointerdown', outside)
    document.addEventListener('keydown', key)
    return () => {
      document.removeEventListener('pointerdown', outside)
      document.removeEventListener('keydown', key)
    }
  }, [open])
  return (
    <span ref={box}>
      <button type="button" className="inf" aria-expanded={open} aria-label="Why results can differ" title="Why results can differ" onClick={() => setOpen((v) => !v)}>
        <Info size={16} />
      </button>
      <span role="status">
        {open && (
          <span className="tip">
            <b>Why results can differ</b>
            <span>
              Each analysis reflects the news and documents available on the date it was run. A newer one uses recent web information and your current documents, so each profile stays relevant.
            </span>
          </span>
        )}
      </span>
    </span>
  )
}

// Every past analysis of one prospect for one selling company, 20 at a time. Going to one
// and coming Back reopens the panel in the same order, as long and at the same scroll.
export default function PastAnalyses({ name, seller, signedIn, onClose }) {
  const location = useLocation()
  const [saved] = useState(() => readSaved(location.key))
  const [order, setOrder] = useState(saved?.order === 'oldest' ? 'oldest' : 'newest')
  const body = useRef(null)
  const cards = useRef(null)
  const list = usePaged(`/api/prospect-runs?name=${encodeURIComponent(name)}&for=${encodeURIComponent(seller)}&order=${order}`, {
    first: Math.max(STEP, Math.min(100, saved?.count || 0)),
    step: STEP,
  })
  const head = list.head
  const sorting = useLate(list.loading && Boolean(head))
  const runs = list.bodies.flatMap((b) => b.runs)
  const restored = useRef(false)
  useMoves(cards, head?.order)

  useLayoutEffect(() => {
    if (!head || !body.current) return
    body.current.scrollTop = restored.current ? 0 : saved?.scroll || 0
    restored.current = true
  }, [head?.order])

  const remember = () => {
    try {
      sessionStorage.setItem(saveKey(location.key), JSON.stringify({ count: runs.length, scroll: body.current?.scrollTop || 0, order }))
    } catch {
      /* private mode: Back still reopens the panel, from the top */
    }
  }

  const total = head?.total
  const sorted = order === 'newest' ? 'Newest first' : 'Oldest first'
  const by = head ? head.for : seller
  return (
    <SidePanel
      open
      onClose={onClose}
      className="past"
      title={head?.name || name}
      subtitle={
        <>
          {by && <span className="past-for wrap-any">for {by}</span>}
          {total != null && (
            <span className="past-n">
              {total === 1 ? '1 analysis' : `${total} past analyses`}
              <WhyDiffer />
            </span>
          )}
        </>
      }
      action={
        total > 1 && (
          <button type="button" className={`srt${order === 'oldest' ? ' up' : ''}`} aria-label={`Sorted ${sorted.toLowerCase()}. Change the order`} onClick={() => setOrder(order === 'newest' ? 'oldest' : 'newest')}>
            {sorting ? <LoaderCircle size={17} className="spin" /> : <ArrowDown size={17} />}
            <span aria-live="polite">{sorted}</span>
          </button>
        )
      }
      returnFocusId={pastLinkId(name, seller)}
      bodyRef={body}
    >
      {list.loading && !head && (
        <p>
          <Late on label="Loading analyses" />
        </p>
      )}
      {list.error && <ErrorState error={list.error} onRetry={list.reload} />}
      <ul className="pcs" ref={cards}>
        {runs.map((r) => (
          <Card key={r.run_id} run={r} signedIn={signedIn} onOpen={remember} />
        ))}
      </ul>
      {list.moreError && (
        <p className="error-text" role="alert">
          The next analyses did not load. Try again.
        </p>
      )}
      {list.hasMore && (
        <BusyButton small className="btn btn-sm past-more" onClick={list.more} busy={list.loadingMore} disabled={list.loading}>
          Show more
        </BusyButton>
      )}
    </SidePanel>
  )
}
