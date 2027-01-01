import { useEffect, useRef, useState } from 'react'

// A small panel under a header button. Escape, a click outside, or a choice closes it;
// Escape gives the focus back to the button.
export function useMenu() {
  const [open, setOpen] = useState(false)
  const box = useRef(null)
  const button = useRef(null)
  useEffect(() => {
    if (!open) return undefined
    const key = (e) => {
      if (e.key !== 'Escape') return
      setOpen(false)
      button.current?.focus()
    }
    const press = (e) => {
      if (!box.current?.contains(e.target)) setOpen(false)
    }
    document.addEventListener('keydown', key)
    document.addEventListener('mousedown', press)
    return () => {
      document.removeEventListener('keydown', key)
      document.removeEventListener('mousedown', press)
    }
  }, [open])
  return { open, box, button, toggle: () => setOpen((o) => !o), close: () => setOpen(false) }
}
