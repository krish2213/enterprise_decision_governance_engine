import { useEffect, useRef } from 'react'

// A modal on the native <dialog>: focus moves in, Escape closes, focus returns.
export default function Dialog({ open, onClose, labelledBy, children, className = '' }) {
  const ref = useRef(null)
  useEffect(() => {
    const d = ref.current
    if (!d) return
    if (open && !d.open) d.showModal()
    if (!open && d.open) d.close()
  }, [open])
  return (
    <dialog
      ref={ref}
      className={`dlg ${className}`}
      aria-labelledby={labelledBy}
      onCancel={(e) => {
        e.preventDefault()
        onClose?.()
      }}
    >
      {open ? children : null}
    </dialog>
  )
}
