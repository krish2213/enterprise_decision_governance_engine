import { useEffect, useRef, useState } from 'react'

// A small panel under a header button. Escape, a click outside, its close button or a
// choice closes it, and the focus goes back to the button, unless the click gave it to
// something else.
export function useMenu() {
  const [open, setOpen] = useState(false)
  const box = useRef(null)
  const button = useRef(null)
  const shut = () => {
    setOpen(false)
    button.current?.focus()
  }
  useEffect(() => {
    if (!open) return undefined
    const key = (e) => {
      if (e.key === 'Escape') shut()
    }
    const press = (e) => {
      if (box.current?.contains(e.target)) return
      setOpen(false)
      setTimeout(() => {
        if (document.activeElement === document.body) button.current?.focus()
      })
    }
    document.addEventListener('keydown', key)
    document.addEventListener('mousedown', press)
    return () => {
      document.removeEventListener('keydown', key)
      document.removeEventListener('mousedown', press)
    }
  }, [open])
  return { open, box, button, toggle: () => setOpen((o) => !o), close: () => setOpen(false), shut }
}
