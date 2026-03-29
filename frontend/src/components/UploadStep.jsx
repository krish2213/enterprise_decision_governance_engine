import { useState, useRef, useEffect } from 'react'
import { Upload, FileText, ArrowRight, CheckCircle, Loader2, AlertCircle, RefreshCw, Building2, X, Files } from 'lucide-react'
import { Check } from 'lucide-react'

const StepIndicator = ({ current }) => (
  <div className="flex items-center gap-1.5">
    {[1,2,3,4].map(n => (
      <div key={n} className="flex items-center gap-1.5">
        <div className="w-6 h-6 rounded-full flex items-center justify-center text-xs font-bold transition-all duration-300"
          style={{
            background: n < current ? 'var(--success)' : n === current ? 'var(--amber-primary)' : 'var(--surface-3)',
            color: n <= current ? 'var(--surface)' : 'var(--text-muted)',
          }}>
          {n < current ? <Check size={12} strokeWidth={3} /> : n}
        </div>
        {n < 4 && <div className="w-6 h-px transition-all duration-500"
          style={{ background: n < current ? 'var(--success)' : 'var(--border)' }} />}
      </div>
    ))}
  </div>
)

function FileRow({ entry, onRemove }) {
  const { file, status, error } = entry
  const sizeKB = (file.size / 1024).toFixed(1)
  const statusIcon = {
    pending:   <FileText size={14} style={{ color: 'var(--amber-primary)' }} />,
    uploading: <Loader2 size={14} className="animate-spin" style={{ color: 'var(--amber-primary)' }} />,
    done:      <CheckCircle size={14} color="#22c55e" />,
    error:     <AlertCircle size={14} color="#ef4444" />,
  }[status]
  const statusColor = { pending: 'var(--text-muted)', uploading: 'var(--amber-primary)', done: '#22c55e', error: '#ef4444' }[status]
  const borderColor = status === 'error' ? 'rgba(239,68,68,0.3)' : status === 'done' ? 'rgba(34,197,94,0.2)' : 'var(--border)'
  return (
    <div className="flex items-center gap-3 px-3 py-2.5 rounded-lg"
      style={{ background: 'var(--surface-3)', border: `1px solid ${borderColor}` }}>
      <div className="shrink-0">{statusIcon}</div>
      <div className="flex-1 min-w-0">
        <p className="text-xs font-semibold truncate" style={{ color: 'var(--text-primary)' }}>{file.name}</p>
        <p className="text-xs" style={{ color: statusColor }}>
          {status === 'pending'   && `${sizeKB} KB — ready to upload`}
          {status === 'uploading' && 'Uploading & indexing...'}
          {status === 'done'      && `${sizeKB} KB — indexed `}
          {status === 'error'     && (error || 'Upload failed')}
        </p>
      </div>
      {status !== 'uploading' && (
        <button onClick={() => onRemove(file.name)}
          className="shrink-0 w-5 h-5 rounded flex items-center justify-center hover:bg-red-500/20"
          style={{ color: 'var(--text-muted)' }}>
          <X size={12} />
        </button>
      )}
    </div>
  )
}

export default function UploadStep({ onNext, addToast, setPrincipalCompanyName }) {
  const [files, setFiles] = useState([])
  const [uploading, setUploading] = useState(false)
  const [dragOver, setDragOver] = useState(false)
  const [alreadyIndexed, setAlreadyIndexed] = useState(false)
  const [checkingIndex, setCheckingIndex] = useState(true)
  const [companyName, setCompanyName] = useState('')
  const [nameError, setNameError] = useState('')
  const inputRef = useRef()

  const allDone    = files.length > 0 && files.every(f => f.status === 'done')
  const anyPending = files.some(f => f.status === 'pending')
  const pendingCount = files.filter(f => f.status === 'pending').length
  const canContinue = (allDone || alreadyIndexed) && companyName.trim()

  useEffect(() => {
    fetch('/api/check/principal')
      .then(r => r.json())
      .then(data => {
        if (data.ready) {
          setAlreadyIndexed(true)
          addToast('info', 'Existing indexed documents detected. You can proceed or add more files.')
        }
      })
      .catch(() => {})
      .finally(() => setCheckingIndex(false))
  }, [])

  const addFiles = (incoming) => {
    const seen = new Set(files.map(f => f.file.name))
    const valid = []
    for (const f of incoming) {
      if (f.name.split('.').pop().toLowerCase() !== 'txt') {
        addToast('error', `"${f.name}" skipped — only TXT files accepted.`)
        continue
      }
      if (seen.has(f.name)) { addToast('warning', `"${f.name}" already in list.`); continue }
      valid.push({ file: f, status: 'pending', error: null })
      seen.add(f.name)
    }
    if (valid.length) setFiles(prev => [...prev, ...valid])
  }

  const removeFile = (name) => setFiles(prev => prev.filter(f => f.file.name !== name))

  const updateStatus = (name, status, error = null) =>
    setFiles(prev => prev.map(f => f.file.name === name ? { ...f, status, error } : f))

  const handleUploadAll = async () => {
    const pending = files.filter(f => f.status === 'pending')
    if (!pending.length) return
    setUploading(true)
    let ok = 0
    for (const entry of pending) {
      updateStatus(entry.file.name, 'uploading')
      try {
        const fd = new FormData()
        fd.append('file', entry.file)
        const res = await fetch('/api/upload/principal', { method: 'POST', body: fd })
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        const data = await res.json()
        if (data.success) { updateStatus(entry.file.name, 'done'); ok++ }
        else updateStatus(entry.file.name, 'error', data.error || 'Upload failed')
      } catch (e) {
        updateStatus(entry.file.name, 'error', e.message.includes('fetch') ? 'Cannot reach Flask API' : e.message)
      }
    }
    setUploading(false)
    if (ok > 0) { addToast('success', `${ok} file${ok > 1 ? 's' : ''} indexed successfully.`); setAlreadyIndexed(false) }
    const failed = pending.length - ok
    if (failed > 0) addToast('error', `${failed} file${failed > 1 ? 's' : ''} failed to upload.`)
  }

  const handleContinue = () => {
    if (!companyName.trim()) { setNameError('Please enter your principal company name'); return }
    setPrincipalCompanyName(companyName.trim())
    onNext()
  }

  if (checkingIndex) {
    return (
      <div className="min-h-screen flex items-center justify-center" style={{ background: 'var(--surface)' }}>
        <div className="flex flex-col items-center gap-4">
          <Loader2 size={32} className="animate-spin" style={{ color: 'var(--amber-primary)' }} />
          <p className="text-sm" style={{ color: 'var(--text-muted)' }}>Checking system status...</p>
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-screen flex flex-col" style={{ background: 'var(--surface)' }}>
      <header className="px-8 py-5 flex items-center justify-between border-b" style={{ borderColor: 'var(--border)' }}>
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg flex items-center justify-center btn-shimmer" style={{ background: 'var(--amber-primary)' }}>
            <span className="text-black font-bold text-sm">EDGE</span>
          </div>
          <h1 className="text-xl font-semibold gradient-text">B2B Compatibility Engine</h1>
        </div>
        <StepIndicator current={1} />
      </header>

      <div className="flex-1 flex items-center justify-center px-8 py-12">
        <div className="w-full max-w-xl animate-float-in">
          <div className="text-center mb-8">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs mb-6"
              style={{ background: 'var(--amber-glow)', border: '1px solid var(--border)', color: 'var(--amber-primary)' }}>
              STEP 1 OF 4
            </div>
            <h2 className="text-3xl font-bold mb-3" style={{ color: 'var(--text-primary)' }}>
              Your Company Profile
            </h2>
            <p className="text-base leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
              Tell us about your company and upload your knowledge base for compatibility evaluation.
            </p>
          </div>

          {/* Company Name */}
          <div className="rounded-xl p-6 mb-6" style={{ background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
            <div className="flex items-center gap-2 mb-3">
              <Building2 size={18} style={{ color: 'var(--amber-primary)' }} />
              <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>Principal Company Name</span>
            </div>
            <div className="relative">
              <input
                type="text"
                value={companyName}
                onChange={e => { setCompanyName(e.target.value); if (nameError) setNameError('') }}
                placeholder="e.g., Acme Corporation, TechSolutions Inc."
                className="w-full px-4 py-3 rounded-xl border focus:outline-none transition-all"
                style={{ background: 'var(--surface-3)', borderColor: nameError ? '#ef4444' : 'var(--border)', color: 'var(--text-primary)' }}
              />
              {companyName && !nameError && (
                <CheckCircle size={16} className="absolute right-3 top-1/2 -translate-y-1/2" style={{ color: '#22c55e' }} />
              )}
            </div>
            {nameError && <p className="text-xs mt-2" style={{ color: '#ef4444' }}>{nameError}</p>}
            <p className="text-xs mt-3" style={{ color: 'var(--text-muted)' }}>
              This name will appear in all reports and the PDF cover page.
            </p>
          </div>

          {/* Knowledge Base */}
          <div className="rounded-xl p-6" style={{ background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
            <div className="flex items-center gap-2 mb-4">
              <Files size={18} style={{ color: 'var(--amber-primary)' }} />
              <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>Company Knowledge Base</span>
              <span className="ml-auto text-xs px-2 py-0.5 rounded-full"
                style={{ background: 'var(--surface-3)', color: 'var(--text-muted)', border: '1px solid var(--border)' }}>
                TXT · Multiple files
              </span>
            </div>

            {/* Already indexed banner */}
            {alreadyIndexed && files.length === 0 && (
              <div className="rounded-lg p-4 mb-4 flex items-center gap-3"
                style={{ background: 'rgba(34,197,94,0.08)', border: '1px solid rgba(34,197,94,0.3)' }}>
                <CheckCircle size={18} color="#22c55e" />
                <div className="flex-1">
                  <p className="text-sm font-semibold text-green-400">Documents already indexed</p>
                  <p className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                    Your vector store has existing company data. Proceed or add more files to extend it.
                  </p>
                </div>
                <button onClick={() => setAlreadyIndexed(false)}
                  className="flex items-center gap-1 text-xs px-2 py-1 rounded-lg"
                  style={{ color: 'var(--text-muted)', border: '1px solid var(--border)' }}>
                  <RefreshCw size={11} /> Replace
                </button>
              </div>
            )}

            {/* Drop zone */}
            <div
              className={`drop-zone rounded-xl p-6 text-center cursor-pointer mb-4 transition-all ${dragOver ? 'dragover' : ''}`}
              style={{ background: 'var(--surface-3)', border: `2px dashed ${dragOver ? 'var(--amber-primary)' : 'var(--border)'}` }}
              onDragOver={e => { e.preventDefault(); setDragOver(true) }}
              onDragLeave={() => setDragOver(false)}
              onDrop={e => { e.preventDefault(); setDragOver(false); addFiles(Array.from(e.dataTransfer.files)) }}
              onClick={() => inputRef.current?.click()}
            >
              <input ref={inputRef} type="file" accept=".txt" multiple className="hidden"
                onChange={e => { addFiles(Array.from(e.target.files)); e.target.value = '' }} />
              <div className="flex flex-col items-center gap-3">
                <div className="w-14 h-14 rounded-2xl flex items-center justify-center"
                  style={{ background: 'var(--surface-4)', border: '1px solid var(--border)' }}>
                  <Upload size={24} style={{ color: 'var(--amber-primary)' }} />
                </div>
                <div>
                  <p className="font-semibold text-sm mb-1" style={{ color: 'var(--text-primary)' }}>
                    Drop files here or click to browse
                  </p>
                  <p className="text-xs" style={{ color: 'var(--text-muted)' }}>
                    TXT files · Services, capabilities, strategy · Multiple files supported
                  </p>
                </div>
              </div>
            </div>

            {/* File list */}
            {files.length > 0 && (
              <div className="mb-4">
                <div className="flex items-center justify-between mb-2">
                  <span className="text-xs uppercase tracking-wider" style={{ color: 'var(--text-muted)' }}>
                    {files.length} file{files.length > 1 ? 's' : ''} queued
                  </span>
                  {anyPending && !uploading && (
                    <button onClick={() => setFiles(prev => prev.filter(f => f.status !== 'pending'))}
                      className="text-xs" style={{ color: 'var(--text-muted)' }}>
                      Clear pending
                    </button>
                  )}
                </div>
                <div className="flex flex-col gap-2">
                  {files.map(entry => (
                    <FileRow key={entry.file.name} entry={entry} onRemove={removeFile} />
                  ))}
                </div>
              </div>
            )}

            {/* Buttons */}
            <div className="flex flex-col gap-3">
              {anyPending && (
                <button onClick={handleUploadAll} disabled={uploading}
                  className="w-full flex items-center justify-center gap-2 py-3 rounded-xl font-semibold text-sm btn-shimmer"
                  style={{ background: 'var(--amber-primary)', color: 'var(--surface)' }}>
                  {uploading
                    ? <><Loader2 size={15} className="animate-spin" /> Uploading & indexing...</>
                    : <><Upload size={15} /> Upload & Index {pendingCount} file{pendingCount > 1 ? 's' : ''}</>}
                </button>
              )}
              <button onClick={handleContinue} disabled={!canContinue}
                className="w-full flex items-center justify-center gap-2 py-3 rounded-xl font-semibold text-sm btn-shimmer transition-all"
                style={{
                  background: canContinue ? 'linear-gradient(135deg, var(--amber-primary), var(--amber-deep))' : 'var(--surface-3)',
                  color: canContinue ? 'var(--surface)' : 'var(--text-muted)',
                  cursor: canContinue ? 'pointer' : 'not-allowed',
                }}>
                Continue to Next Step 
              </button>
            </div>
          </div>

          <p className="text-xs text-center mt-6" style={{ color: 'var(--text-muted)' }}>
            Upload multiple knowledge base files to improve analysis coverage and depth.
          </p>
        </div>
      </div>
    </div>
  )
}