import { FontAwesomeIcon } from '@fortawesome/react-fontawesome'
import { config } from '@fortawesome/fontawesome-svg-core'
import {
  faBan,
  faCheck,
  faCircleCheck,
  faCircleQuestion,
  faCircleXmark,
  faEye,
  faHourglassHalf,
  faMagnifyingGlass,
  faRotateRight,
  faShieldHalved,
  faTriangleExclamation,
  faXmark,
} from '@fortawesome/free-solid-svg-icons'
import { cva } from 'class-variance-authority'

import { cn } from '../lib/cn'

// Font Awesome's CSS is imported once in index.css, so it is not injected at runtime.
config.autoAddCss = false

export function Icon({ icon, className, label }) {
  return (
    <FontAwesomeIcon
      icon={icon}
      className={cn('shrink-0', className)}
      aria-hidden={label ? undefined : true}
      title={label}
      fixedWidth
    />
  )
}

export const button = cva(
  'inline-flex items-center justify-center gap-2 rounded-[3px] text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 select-none',
  {
    variants: {
      variant: {
        primary: 'bg-accent text-on-accent hover:brightness-110 px-4 h-9',
        secondary: 'border border-rule-strong bg-surface text-ink hover:bg-sunken px-4 h-9',
        quiet: 'text-ink-2 hover:text-ink hover:bg-sunken px-2 h-8',
      },
    },
    defaultVariants: { variant: 'primary' },
  },
)

export function Button({ variant, className, ...props }) {
  return <button type="button" className={cn(button({ variant }), className)} {...props} />
}

// One page-header pattern for every screen: tab label, title, one-line purpose, action right.
export function PageHeader({ eyebrow, title, purpose, action }) {
  return (
    <header className="flex flex-col gap-4 border-b border-rule pb-6 sm:flex-row sm:items-end sm:justify-between">
      <div className="max-w-2xl">
        {eyebrow && <p className="eyebrow mb-2">{eyebrow}</p>}
        <h1 className="text-[1.75rem] leading-tight font-semibold tracking-[-0.01em] text-ink">
          {title}
        </h1>
        {purpose && <p className="mt-2 text-[0.9375rem] leading-relaxed text-ink-2">{purpose}</p>}
      </div>
      {action && <div className="shrink-0">{action}</div>}
    </header>
  )
}

// ── labels that never rely on colour alone: an icon and a word every time ───

const OUTCOMES = {
  Pursue: { tone: 'text-ok border-ok', icon: faCircleCheck },
  'Qualify Further': { tone: 'text-accent border-accent', icon: faMagnifyingGlass },
  Monitor: { tone: 'text-warn border-warn', icon: faEye },
  'Do Not Pursue': { tone: 'text-fail border-fail', icon: faBan },
  'Insufficient Evidence': { tone: 'text-ink-3 border-rule-strong', icon: faCircleQuestion },
}

export function OutcomeLabel({ outcome, rule, size = 'sm' }) {
  if (!outcome) return <span className="text-sm text-ink-3">No outcome</span>
  const o = OUTCOMES[outcome] || OUTCOMES['Insufficient Evidence']
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1.5 border-l-2 pl-2 font-medium whitespace-nowrap',
        o.tone,
        size === 'lg' ? 'text-lg' : 'text-sm',
      )}
    >
      <Icon icon={o.icon} className="text-[0.85em]" />
      {outcome}
      {rule != null && <span className="tabular font-normal text-ink-3">· rule {rule}</span>}
    </span>
  )
}

const RUN_STATUS = {
  queued: { text: 'Queued', icon: faHourglassHalf, tone: 'text-ink-3' },
  running: { text: 'Running', icon: faHourglassHalf, tone: 'text-ink-2' },
  awaiting_approval: { text: 'Awaiting approval', icon: faHourglassHalf, tone: 'text-warn' },
  approved: { text: 'Approved, CRM login pending', icon: faCheck, tone: 'text-ok' },
  completed: { text: 'Completed', icon: faCheck, tone: 'text-ok' },
  rejected: { text: 'Rejected', icon: faXmark, tone: 'text-ink-2' },
  failed: { text: 'Failed', icon: faCircleXmark, tone: 'text-fail' },
}

export function RunStatus({ status }) {
  const s = RUN_STATUS[status] || { text: status || 'Unknown', icon: faCircleQuestion, tone: 'text-ink-3' }
  return (
    <span className={cn('inline-flex items-center gap-1.5 text-sm whitespace-nowrap', s.tone)}>
      <Icon icon={s.icon} className="text-[0.8em]" />
      {s.text}
    </span>
  )
}

export function CheckStatus({ status }) {
  const value = status || 'Not cross-checked'
  const tone =
    value === 'Cross-checked' ? 'text-ok' : value === 'Partly cross-checked' ? 'text-warn' : 'text-ink-3'
  return (
    <span className={cn('inline-flex items-center gap-1.5 text-sm whitespace-nowrap', tone)}>
      <Icon icon={value === 'Cross-checked' ? faShieldHalved : faTriangleExclamation} className="text-[0.8em]" />
      {value}
    </span>
  )
}

// ── loading, empty and error ────────────────────────────────────────────────

export function Skeleton({ className }) {
  return <div className={cn('skeleton h-4', className)} aria-hidden="true" />
}

export function EmptyState({ title, children }) {
  return (
    <div className="border border-dashed border-rule-strong px-6 py-12 text-center">
      <p className="font-medium text-ink">{title}</p>
      {children && <div className="mx-auto mt-2 max-w-md text-sm text-ink-2">{children}</div>}
    </div>
  )
}

export function ErrorNote({ message, onRetry }) {
  return (
    <div role="alert" className="flex items-start gap-3 border-l-2 border-fail bg-surface px-4 py-3">
      <Icon icon={faCircleXmark} className="mt-0.5 text-fail" />
      <div className="flex-1 text-sm text-ink">
        <span className="font-medium text-fail">Failed. </span>
        {message}
      </div>
      {onRetry && (
        <Button variant="quiet" onClick={onRetry}>
          <Icon icon={faRotateRight} /> Retry
        </Button>
      )}
    </div>
  )
}
