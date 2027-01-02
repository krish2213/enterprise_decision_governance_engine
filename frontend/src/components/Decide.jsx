import { CircleCheck, Pencil, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { personName } from '../lib/api'
import { saveOnce } from '../lib/decide'
import { friendlyMessage } from '../lib/errorWords'
import { possessive, sentence } from '../lib/format'
import { useWait } from '../lib/waits'
import { withEdge } from './Edge'
import { StateBlock } from './States'
import Status from './Status'
import { BusyButton } from './Wait'
import ZohoLogo from './ZohoLogo'

// Decide (design: 06 to 06c). A person makes every decision, and it is final: each way opens
// its own box first, so nothing is decided with one click. What may be chosen, the meanings
// and the length of a reason come from the server, which checks them again.

function ReasonList({ rows, mark, none, outcome }) {
  if (!rows.length) return <p className="rs-d">{none}</p>
  return (
    <ul className="rs">
      {rows.map((r) => (
        <li key={r.id}>
          {mark}
          <div>
            <p className="rs-t wrap-any">{r.title}</p>
            <p className="rs-d wrap-any">
              {r.line}
              {r.deciding && outcome && ` It\u2019s the reason for ${outcome}.`}
            </p>
          </div>
        </li>
      ))}
    </ul>
  )
}

export function Reasons({ run }) {
  const r = run.result?.reasons
  const outcome = sentence(run.outcome?.outcome)
  return (
    <section className="split">
      <div className="scut" aria-hidden="true" />
      <div className="sl">
        <h2 className="split-h">Reasons to go ahead</h2>
        <ReasonList rows={r?.for || []} mark={<Status is="confirmed" size={24} />} none="No claim was confirmed by Quality Assurance." />
      </div>
      <div className="sr">
        <h2 className="split-h">Reasons to hold back</h2>
        <ReasonList rows={r?.against || []} mark={<Status is="notConfirmed" size={24} />} none={run.outcome ? 'Nothing holds this outcome back.' : 'This analysis has no record of reasons.'} outcome={outcome} />
      </div>
    </section>
  )
}

const SyncTo = () => (
  <>
    Sync to <ZohoLogo width={58} height={25} />
  </>
)

function Options({ org, recommended, syncs, onAsk, back }) {
  const box = useRef(null)
  // Cancel brings the keyboard back to the box it came from.
  useEffect(() => {
    if (back) box.current.querySelector(`[data-ask="${back}"]`)?.focus()
  }, [back])
  const options = [
    ['approve', CircleCheck, recommended ? `Approve ${recommended}` : 'Approve', withEdge('You agree with {edge}\u2019s recommendation.'), syncs && <SyncTo />],
    recommended && ['change', Pencil, 'Change the outcome', 'Select a different recommendation.', 'Reason required'],
    ['reject', X, 'Reject', `Decline ${org} as a prospect.`, 'Reason required'],
  ].filter(Boolean)
  return (
    <div className="opts" role="group" aria-label="Your decision" ref={box}>
      {options.map(([key, Icon, title, text, foot]) => (
        <button key={key} type="button" className={`opt opt-${key}`} data-ask={key} onClick={() => onAsk(key)}>
          <span className="opt-i">
            <Icon size={20} />
          </span>
          <span className="opt-w">
            <span className="opt-t">{title}</span>
            <span className="opt-d wrap-any">{text}</span>
            {foot && <span className="opt-f">{foot}</span>}
          </span>
        </button>
      ))}
    </div>
  )
}

function Picks({ choices, sends, picked, onPick, disabled }) {
  return (
    <div className="picks" role="radiogroup" aria-label="New recommendation">
      {choices.map((c) => (
        <label key={c.outcome} className="pick">
          <input type="radio" name="outcome" value={c.outcome} checked={picked === c.outcome} onChange={() => onPick(c.outcome)} disabled={disabled} />
          <span>
            <span className="pick-t">{sentence(c.outcome)}</span>
            <span className="pick-d">{c.meaning}</span>
            {sends && c.synced && (
              <span className="pick-s">
                <SyncTo />
              </span>
            )}
          </span>
        </label>
      ))}
    </div>
  )
}

const HINTS = {
  approve: 'Add anything your sales team should know',
  change: 'What changes the recommendation?',
  reject: 'For example, a conflict with an existing client',
}

const wordsIn = (text) => (text.trim() ? text.trim().split(/\s+/).length : 0)

function Ask({ ask, run, recommended, why, setWhy, onCancel, onDone }) {
  const { choices, reason_words: maxWords, reason_chars: maxChars } = run.deciding
  const [to, setTo] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const form = useRef(null)
  const org = run.org_name
  useWait(busy, { process: 'save', line: false })
  useEffect(() => {
    form.current.querySelector('input, textarea').focus()
  }, [])

  const words = wordsIn(why)
  const long = words > maxWords || why.trim().length > maxChars
  const missing = long || (ask !== 'approve' && !words) || (ask === 'change' && !to)
  const title = { approve: recommended ? `Approve ${recommended}` : 'Approve', change: 'Change the outcome', reject: `Reject ${org}` }[ask]
  const text = {
    approve: run.result?.why ? withEdge(`{edge} recommended this: ${run.result.why}`) : null,
    change: withEdge(`{edge} recommended ${recommended}. Select your recommendation and say why.`),
    reject: 'Tell your team why this prospect is being declined.',
  }[ask]
  const confirm = { approve: 'Confirm approval', change: 'Confirm change', reject: `Reject ${org}` }[ask]

  const submit = async (e) => {
    e.preventDefault()
    if (busy || missing) return
    setBusy(true)
    setError(null)
    const body = { actor: personName(), reason: why.trim() }
    if (ask === 'change') Object.assign(body, { override_outcome: to, override_reason: why.trim() })
    try {
      onDone(await saveOnce(run, ask === 'reject' ? 'reject' : 'approve', body))
    } catch (err) {
      setError(err)
      setBusy(false)
    }
  }

  return (
    <form ref={form} className={`ask ask-box ask-${ask}`} onSubmit={submit}>
      <h2 className="ask-h wrap-any">{title}</h2>
      {text && <p className="ask-p">{text}</p>}
      {ask === 'change' && <Picks choices={choices.filter((c) => c.outcome !== run.outcome?.outcome)} sends={run.crm?.sends} picked={to} onPick={setTo} disabled={busy} />}
      <label className="label" htmlFor="why">
        Reason{ask === 'approve' && <span className="opt-o"> (optional)</span>}
      </label>
      <textarea id="why" className="field" rows={2} value={why} placeholder={HINTS[ask]} readOnly={busy} onChange={(e) => setWhy(e.target.value)} required={ask !== 'approve'} aria-invalid={long || undefined} aria-describedby="why-n" />
      <p id="why-n" className={`ask-n${long ? ' over' : ''}`} aria-live="polite">
        {words} of {maxWords} words{words <= maxWords && long && `. At most ${maxChars} characters.`}
      </p>
      {error && (
        <p className="error-text" role="alert">
          {friendlyMessage(error)}
        </p>
      )}
      <div className="ask-btns">
        <BusyButton type="submit" className="btn ask-go" busy={busy} disabled={missing}>
          {confirm}
        </BusyButton>
        <button type="button" className="btn" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
      </div>
    </form>
  )
}

function SyncOff({ crm }) {
  if (!crm || crm.sends) return null
  const broken = crm.mode === 'invalid'
  return (
    <div className="dec-off">
      <StateBlock
        mark={broken ? 'failed' : 'skipped'}
        size={26}
        title={broken ? 'The Zoho setting is not valid' : 'Zoho sync is off'}
        text={broken ? 'No decision can be saved until the setting is fixed on the server.' : 'Your decision is still recorded. No lead is created.'}
      />
    </div>
  )
}

export default function Decide({ run, onDone }) {
  const [ask, setAsk] = useState(null) // 'approve' | 'change' | 'reject'
  const [back, setBack] = useState(null)
  const [whys, setWhys] = useState({}) // what was typed stays with its own box
  const outcome = run.outcome?.outcome
  const recommended = sentence(outcome)
  const syncs = run.crm?.sends && run.deciding.choices.some((c) => c.outcome === outcome && c.synced)
  return (
    <div className="ask">
      <Reasons run={run} />
      <div className="pad dec-body">
        <SyncOff crm={run.crm} />
        {ask ? (
          <Ask
            key={ask}
            ask={ask}
            run={run}
            recommended={recommended}
            why={whys[ask] || ''}
            setWhy={(t) => setWhys((w) => ({ ...w, [ask]: t }))}
            onCancel={() => {
              setBack(ask)
              setAsk(null)
            }}
            onDone={onDone}
          />
        ) : (
          <Options org={run.org_name} recommended={recommended} syncs={syncs} onAsk={setAsk} back={back} />
        )}
        <p className="dec-foot wrap-any">This decision is final and will be recorded as {possessive(personName())}.</p>
      </div>
    </div>
  )
}
