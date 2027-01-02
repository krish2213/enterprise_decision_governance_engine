import { useEffect, useRef } from 'react'

import { useCover } from '../lib/waits'

// A modal on the native <dialog>: focus moves in, Escape and a click outside close it, and
// focus returns to what opened it. It waits for the loading screen to leave before it opens.
export default function Dialog({ open, onClose, labelledBy, children, className = '' }) {
  const ref = useRef(null)
  const pressedOutside = useRef(false)
  const shown = useRef(false)
  const covered = Boolean(useCover().phase)
  const show = open && (shown.current || !covered)
  useEffect(() => {
    shown.current = show
    const d = ref.current
    if (!d || !show) return undefined
    const opener = document.activeElement
    if (!d.open) d.showModal()
    return () => {
      if (d.open) d.close()
      if (opener?.isConnected && typeof opener.focus === 'function') opener.focus()
    }
  }, [show])
  return (
    <dialog
      ref={ref}
      className={`dlg ${className}`}
      aria-labelledby={labelledBy}
      onCancel={(e) => {
        e.preventDefault()
        onClose?.()
      }}
      // The dialog element itself is only hit outside its content. Both halves of the
      // click count: selecting text and letting go outside must not close it.
      onMouseDown={(e) => {
        pressedOutside.current = e.target === ref.current
      }}
      onClick={(e) => {
        if (e.target === ref.current && pressedOutside.current) onClose?.()
      }}
    >
      {show ? children : null}
    </dialog>
  )
}
