import { useState, useRef } from 'react'
import { Search, Upload, FileText, ArrowRight, ArrowLeft, Loader2, CheckCircle, X } from 'lucide-react'
import { Check } from 'lucide-react'
const StepIndicator = ({ current }) => (
  <div className="flex items-center gap-1.5">
    {[1,2,3,4].map(n => (
      <div key={n} className="flex items-center gap-1.5">
        <div className="w-6 h-6 rounded-full flex items-center justify-center text-xs  font-bold transition-all duration-300"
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

export default function ClientInputStep({ onNext, onBack, addToast, principalCompanyName }) {
  const [orgName, setOrgName] = useState('')
  const [clientFile, setClientFile] = useState(null)
  const [clientUploaded, setClientUploaded] = useState(false)
  const [uploadId, setUploadId] = useState(null)
  const [uploading, setUploading] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [apiError, setApiError] = useState(null)
  const inputRef = useRef()

  const handleClientFile = (f) => {
    if (!f) return
    const ext = f.name.split('.').pop().toLowerCase()
    if (!['pdf', 'txt'].includes(ext)) {
      addToast('error', 'Only PDF or TXT files accepted.')
      return
    }
    setClientFile(f)
    setClientUploaded(false)
    setUploadId(null)
  }

  const uploadClientDoc = async () => {
    if (!clientFile) return
    setUploading(true)
    try {
      const formData = new FormData()
      formData.append('file', clientFile)
      const res = await fetch('/api/upload/client', { method: 'POST', body: formData })
      if (!res.ok) throw new Error(`HTTP ${res.status}`)
      const data = await res.json()
      if (data.success) {
        setClientUploaded(true)
        setUploadId(data.upload_id || null)
        addToast('success', data.message || `Client document uploaded.`)
      } else {
        addToast('error', data.error || 'Upload failed.')
      }
    } catch (e) {
      addToast('error', e.message.includes('fetch')
        ? 'Cannot reach Flask API. Is "python api.py" running?'
        : `Upload failed: ${e.message}`)
    } finally {
      setUploading(false)
    }
  }

  const handleProceed = async () => {
    if (!orgName.trim()) {
      addToast('warning', 'Please enter a target organisation name.')
      return
    }
    setSubmitting(true)
    setApiError(null)
    try {
      const res = await fetch('/api/run', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          org_name: orgName.trim(),
          principal_company_name: principalCompanyName || '',
          upload_ids: uploadId ? [uploadId] : [],
        }),
      })
      const data = await res.json()
      if (res.status === 409) {
        addToast('warning', data.error || 'Pipeline already running. Wait for it to complete.')
        setSubmitting(false)
        return
      }
      if (!res.ok || !data.success) {
        throw new Error(data.error || `HTTP ${res.status}`)
      }

      // First toast — fires immediately as the pipeline screen loads
      addToast('info', `Pipeline launched for "${orgName.trim()}". Watch it run live.`)

      // Second toast — delayed 1.5s so it appears sequentially after the first,
      // not stacked on top of it at the same moment
      setTimeout(() => {
        addToast(
          'info',
          'Heads up: Pipeline initialisation can take up to 120 seconds while booting and pre-warming.'
        )
      }, 5300)

      onNext(orgName.trim())
    } catch (e) {
      const msg = e.message.includes('fetch')
        ? 'Cannot reach Flask API. Is "python api.py" running on port 5000?'
        : e.message
      setApiError(msg)
      addToast('error', msg)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="min-h-screen flex flex-col" style={{ background: 'var(--surface)' }}>
      <header className="px-8 py-5 flex items-center justify-between border-b" style={{ borderColor: 'var(--border)' }}>
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg flex items-center justify-center btn-shimmer" style={{ background: 'var(--amber-primary)' }}>
            <span className="text-black font-bold text-sm ">EDGE</span>
          </div>
          <h1 className=" text-xl font-semibold gradient-text">B2B Compatibility Engine</h1>
        </div>
        <StepIndicator current={2} />
      </header>

      <div className="flex-1 flex items-center justify-center px-8">
        <div className="w-full max-w-xl animate-float-in">
          <div className="text-center mb-10">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full text-xs  mb-6"
              style={{ background: 'var(--amber-glow)', border: '1px solid var(--border)', color: 'var(--amber-primary)' }}>
              STEP 2 OF 4
            </div>
            <h2 className=" text-4xl font-bold mb-4" style={{ color: 'var(--text-primary)' }}>
              Target Client<br /><span className="gradient-text text-2xl font-semibold">Configuration</span>
            </h2>
            <p className="text-base leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
              Enter the organisation name to evaluate. Optionally upload internally available client documents for deeper signal synthesis.
            </p>
          </div>

          {/* Org name input */}
          <div className="mb-5">
            <label className="block text-sm font-semibold mb-2" style={{ color: 'var(--text-muted)' }}>
              Target Organisation Name *
            </label>
            <div className="relative">
              <Search size={16} className="absolute left-4 top-1/2 -translate-y-1/2" style={{ color: 'var(--text-muted)' }} />
              <input
                type="text"
                value={orgName}
                onChange={e => { setOrgName(e.target.value); setApiError(null) }}
                onKeyDown={e => e.key === 'Enter' && handleProceed()}
                placeholder="e.g. Marfrig, Thai Union Group, Tyson Foods"
                className="w-full pl-10 pr-4 py-4 rounded-xl text-base outline-none transition-all placeholder:text-[var(--text-muted)]"
                style={{
                  background: 'var(--surface-2)',
                  border: apiError ? '1px solid rgba(239,68,68,0.5)' : '1px solid var(--border)',
                  color: 'var(--text-primary)',
                  fontFamily: 'DM Sans, sans-serif',
                }}
              />
            </div>
            {apiError && (
              <div className="flex items-start gap-2 mt-2 px-3 py-2 rounded-lg animate-float-in"
                style={{ background: 'rgba(239,68,68,0.1)', border: '1px solid rgba(239,68,68,0.3)' }}>
                <span className="text-xs text-red-400 flex-1">{apiError}</span>
                <button onClick={() => setApiError(null)}><X size={12} className="text-red-400" /></button>
              </div>
            )}
          </div>

          {/* Optional client doc */}
          <div className="rounded-xl p-5 mb-6" style={{ background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
            <div className="flex items-center justify-between mb-3">
              <div>
                <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>Internal Client Documents</p>
                <p className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>Enhances analysis depth — skip if not available</p>
              </div>
              <span className="text-xs px-2 py-1 rounded-full "
                style={{ background: 'var(--surface-3)', color: 'var(--text-muted)', border: '1px solid var(--border)' }}>
                OPTIONAL
              </span>
            </div>

            {clientFile ? (
              <div className="flex items-center gap-3">
                <div className="w-9 h-9 rounded-lg flex items-center justify-center shrink-0"
                  style={{ background: clientUploaded ? 'rgba(34,197,94,0.15)' : 'var(--amber-glow)' }}>
                  {clientUploaded ? <CheckCircle size={18} color="#22c55e" /> : <FileText size={18} color="var(--amber-primary)" />}
                </div>
                <span className="text-sm flex-1  truncate" style={{ color: 'var(--text-secondary)' }}>{clientFile.name}</span>
                {!clientUploaded ? (
                  <button onClick={uploadClientDoc} disabled={uploading}
                    className="flex items-center gap-1.5 text-xs px-3 py-1.5 rounded-lg font-semibold shrink-0"
                    style={{ background: 'var(--amber-primary)', color: 'var(--surface)' }}>
                    {uploading
                      ? <><Loader2 size={11} className="animate-spin" /> Uploading...</>
                      : <><Upload size={11} /> Upload</>}
                  </button>
                ) : (
                  <button onClick={() => { setClientFile(null); setClientUploaded(false); setUploadId(null) }}
                    className="text-xs px-2 py-1 rounded-lg"
                    style={{ color: 'var(--text-muted)', border: '1px solid var(--border)' }}>
                    Remove
                  </button>
                )}
              </div>
            ) : (
              <button
                onClick={() => inputRef.current?.click()}
                className="w-full py-3 rounded-xl text-sm flex items-center justify-center gap-2 transition-all"
                style={{ border: '1px dashed var(--border)', color: 'var(--text-muted)', background: 'transparent' }}
                onMouseEnter={e => e.currentTarget.style.borderColor = 'var(--amber-primary)'}
                onMouseLeave={e => e.currentTarget.style.borderColor = 'var(--border)'}>
                <Upload size={14} /> Choose file to upload
              </button>
            )}
            <input ref={inputRef} type="file" accept=".pdf,.txt" className="hidden" onChange={e => handleClientFile(e.target.files[0])} />
          </div>

          {/* Actions */}
          <div className="flex gap-3">
            <button onClick={onBack}
              className="flex items-center gap-2 px-5 py-3 rounded-xl text-sm font-semibold transition-all"
              style={{ background: 'var(--surface-3)', color: 'var(--text-secondary)', border: '1px solid var(--border)' }}>
              <ArrowLeft size={15} /> Back
            </button>
            <button
              onClick={handleProceed}
              disabled={submitting || !orgName.trim()}
              className="flex-1 flex items-center justify-center gap-2 py-3 rounded-xl font-semibold text-sm transition-all btn-shimmer"
              style={{
                background: orgName.trim() && !submitting
                  ? 'linear-gradient(135deg, var(--amber-primary), var(--amber-deep))'
                  : 'var(--surface-3)',
                color: orgName.trim() ? 'var(--surface)' : 'var(--text-muted)',
                cursor: !orgName.trim() || submitting ? 'not-allowed' : 'pointer',
                opacity: submitting ? 0.8 : 1,
              }}>
              {submitting ? (
                <><Loader2 size={15} className="animate-spin" />
                  <span>Launching</span>
                  <span className="flex gap-0.5">
                    <span className="typing-dot" /><span className="typing-dot" /><span className="typing-dot" />
                  </span>
                </>
              ) : <> Run Analysis</>}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}