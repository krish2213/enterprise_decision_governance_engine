import { Ban, Circle, CircleCheck, CircleDashed, CircleExclamationPoint, CircleMinus, CircleX, Info, LoaderCircle } from 'lucide-react'

// Every status mark (design: small states). Meaning is never by colour alone: each comes
// with words beside it, or with `label` for screen readers when it stands alone.
const MARKS = {
  waiting: Circle,
  running: LoaderCircle,
  confirmed: CircleCheck,
  notConfirmed: CircleDashed,
  skipped: CircleMinus,
  rejected: CircleX,
  sentBack: Ban,
  info: Info,
  failed: CircleExclamationPoint,
}

// `tone="orange"` is the finished agent on the live map.
export default function Status({ is, size = 44, label, tone }) {
  const Mark = MARKS[is]
  const a11y = label ? { role: 'img', 'aria-label': label } : { 'aria-hidden': true }
  return <Mark size={size} strokeWidth={2} className={`mk mk-${is}${is === 'running' ? ' spin' : ''}${tone ? ` mk-${tone}` : ''}`} {...a11y} />
}

// The same marks where a list keeps its icon as data.
export const Confirmed = (p) => <Status is="confirmed" {...p} />
export const Failed = (p) => <Status is="failed" {...p} />
export const SentBack = (p) => <Status is="sentBack" {...p} />
