import { useState, useEffect, useCallback } from 'react'
import { CheckCircle, XCircle, AlertCircle, Info, X } from 'lucide-react'

const ICONS = { success: CheckCircle, error: XCircle, warning: AlertCircle, info: Info }

const COLORS = {
  success: 'border border-[var(--border)] bg-[var(--surface-2)] text-green-400',
  error:   'border border-[var(--border)] bg-[var(--surface-2)] text-red-400',
  warning: 'border border-[var(--border)] bg-[var(--surface-2)] text-amber-400',
  // white instead of blue — matches the dark surface aesthetic
  info:    'border border-[var(--border)] bg-[var(--surface-2)] text-[var(--text-primary)]',
}

// Each toast stays visible for 5500ms — long enough to read comfortably,
// and long enough that sequential toasts (delayed 5500ms apart) never overlap.
const TOAST_DURATION = 5000

function Toast({ id, type, message, onRemove }) {
  const Icon = ICONS[type] || Info
  const [visible, setVisible] = useState(false)

  useEffect(() => {
    requestAnimationFrame(() => setVisible(true))
    const t = setTimeout(() => {
      setVisible(false)
      setTimeout(() => onRemove(id), 300)
    }, TOAST_DURATION)
    return () => clearTimeout(t)
  }, [id, onRemove])

  return (
    <div
      className={`flex items-start gap-3 px-4 py-3 rounded-xl border ${COLORS[type]} min-w-[280px] max-w-[400px] shadow-2xl transition-all duration-300`}
      style={{
        opacity: visible ? 1 : 0,
        transform: visible ? 'translateX(0)' : 'translateX(24px)',
        fontFamily: 'DM Sans, sans-serif',
      }}
    >
      <Icon size={16} className="mt-0.5 shrink-0" />
      <p className="text-sm flex-1 leading-relaxed">{message}</p>
      <button onClick={() => onRemove(id)} className="text-current opacity-40 hover:opacity-100 transition-opacity shrink-0 mt-0.5">
        <X size={13} />
      </button>
    </div>
  )
}

export function ToastContainer({ toasts, removeToast }) {
  return (
    <div className="fixed top-5 right-5 z-50 flex flex-col gap-2 pointer-events-none">
      {toasts.map(t => (
        <div key={t.id} className="pointer-events-auto">
          <Toast {...t} onRemove={removeToast} />
        </div>
      ))}
    </div>
  )
}

export function useToast() {
  const [toasts, setToasts] = useState([])
  const addToast = useCallback((type, message) => {
    const id = Date.now() + Math.random()
    setToasts(prev => [...prev.slice(-4), { id, type, message }])
  }, [])
  const removeToast = useCallback((id) => {
    setToasts(prev => prev.filter(t => t.id !== id))
  }, [])
  return { toasts, addToast, removeToast }
}