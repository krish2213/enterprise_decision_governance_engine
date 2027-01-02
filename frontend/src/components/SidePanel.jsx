import { X } from 'lucide-react'
import { useEffect, useRef } from 'react'

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select, textarea, [tabindex]:not([tabindex="-1"])'

// A panel from the right, over the page, on the native modal <dialog>: the page behind is
// inert (focus stays inside), Escape and a click on the dimmed page close it, the page
// does not scroll behind it, and focus returns to `returnFocusId` (or the opener).
// `action` is a button beside Close; `top` stays above the part that scrolls.
export default function SidePanel({ open, onClose, title, subtitle, action, className = '', returnFocusId, bodyRef, top, children }) {
  const ref = useRef(null)
  const opener = useRef(null)

  useEffect(() => {
    const d = ref.current
    if (!d) return undefined
    if (open && !d.open) {
      opener.current = document.activeElement
      d.showModal()
      document.documentElement.classList.add('no-scroll')
    }
    if (!open && d.open) d.close()
    return undefined
  }, [open])

  // Unlock the page and give focus back however the panel closes (or unmounts).
  useEffect(() => {
    if (!open) return undefined
    return () => {
      document.documentElement.classList.remove('no-scroll')
      const back = (returnFocusId && document.getElementById(returnFocusId)) || opener.current
      if (back && back.isConnected && typeof back.focus === 'function') back.focus()
    }
  }, [open, returnFocusId])

  return (
    <dialog
      ref={ref}
      className={`side ${className}`}
      aria-labelledby="side-title"
      onCancel={(e) => {
        e.preventDefault()
        onClose()
      }}
      onClick={(e) => {
        // The dialog element itself is only hit outside its content: the dimmed page.
        if (e.target === ref.current) onClose()
      }}
      onKeyDown={(e) => {
        // A modal dialog lets Tab leave for the browser's own controls; wrap instead.
        if (e.key !== 'Tab') return
        const items = [...ref.current.querySelectorAll(FOCUSABLE)].filter((el) => el.offsetParent !== null || el === document.activeElement)
        if (!items.length) return
        const first = items[0]
        const last = items[items.length - 1]
        if (e.shiftKey && document.activeElement === first) {
          e.preventDefault()
          last.focus()
        } else if (!e.shiftKey && document.activeElement === last) {
          e.preventDefault()
          first.focus()
        }
      }}
    >
      {open && (
        <div className="side-in">
          <div className="side-head">
            <div style={{ flex: 1, minWidth: 0 }}>
              <h2 id="side-title" className="side-t wrap-any">
                {title}
              </h2>
              {subtitle && <div className="side-sub">{subtitle}</div>}
            </div>
            {action}
            <button type="button" className="side-x" aria-label="Close" onClick={onClose}>
              <X size={22} />
            </button>
          </div>
          {top}
          <div className="side-body" ref={bodyRef}>
            {children}
          </div>
        </div>
      )}
    </dialog>
  )
}
