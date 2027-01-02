import { LoaderCircle } from 'lucide-react'

import { useLate } from '../lib/waits'

// The turning mark in the place that is waiting. It keeps its room, so nothing moves when it
// comes or goes.
export function Turning({ on = true, size = 20, label = 'Loading' }) {
  return (
    <span className="late" role="status" style={{ width: size, height: size }}>
      {on && (
        <>
          <LoaderCircle size={size} className="spin" aria-hidden="true" />
          <span className="sr-only">{label}</span>
        </>
      )}
    </span>
  )
}

// The same, after a moment.
export const Late = ({ on, ...rest }) => <Turning on={useLate(on)} {...rest} />

// A button that answers at once: off while it works, with the turning mark in the place of
// its icon. `small`: an action that stays on the page, so the mark comes only after a moment.
// While it works it is off by aria-disabled, so the keyboard keeps its place.
export function BusyButton({ busy, small = false, icon: Icon, after: After, size = 20, disabled, onClick, className = 'btn', children, ...rest }) {
  const late = useLate(busy)
  const turning = small ? late : busy
  const mark = <LoaderCircle size={size} className="spin" aria-hidden="true" />
  return (
    <button
      type="button"
      {...rest}
      className={className}
      disabled={disabled}
      aria-disabled={busy || undefined}
      aria-busy={busy || undefined}
      onClick={(e) => {
        if (busy) e.preventDefault()
        else onClick?.(e)
      }}
    >
      {Icon && (turning ? mark : <Icon size={size} />)}
      {children}
      {After && !turning && <After size={size} />}
      {!Icon && turning && mark}
    </button>
  )
}
