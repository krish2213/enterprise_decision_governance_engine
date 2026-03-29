import { useState, useEffect } from 'react'
import {
  Download, FileText, AlertCircle, CheckCircle, XCircle,
  BarChart3, Building2, Users, TrendingUp, Clock,
  ChevronDown, ChevronRight, Shield, Target, RefreshCw,
  Zap, TrendingDown, Minus, Award, Check, Cpu, Mail, Copy
} from 'lucide-react'
import {
  RadarChart, PolarGrid, PolarAngleAxis, Radar,
  ResponsiveContainer, BarChart, Bar, XAxis, YAxis, Tooltip, Cell
} from 'recharts'
import { generatePDF } from '../utils/pdfGenerator.jsx'

// ── Strip internal score/math language from LLM-generated text fields ─────────
const cleanNote = (text) => {
  if (!text) return text
  return text
    .replace(/Score\s+[+-]?\d+\.\d+\s*\(\d+\.\d+\s*→\s*\d+\.\d+\)\.\s*/gi, '')
    .replace(/Score\s+unchanged\s*\(\d+\.\d+\)\.\s*/gi, '')
    .replace(/Score\s+adjusted\s+\w+\s+[+-]?\d+\.\d+\s*\([^)]+\)\s*(after governance review\.)?\s*/gi, '')
    .replace(/\d+\.\d+\s*→\s*\d+\.\d+/g, '')
    .replace(/^[+-]\d+\.\d+\s*/g, '')
    .trim()
}

// ── Badge ─────────────────────────────────────────────────────────────────────
function Badge({ label, type }) {
  const styles = {
    success: 'bg-green-500/15 text-green-400 border-green-500/30',
    danger: 'bg-red-500/15 text-red-400 border-red-500/30',
    warning: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
    info: 'bg-blue-500/15 text-blue-400 border-blue-500/30',
    neutral: 'bg-gray-500/15 text-gray-400 border-gray-500/30',
    reviewed_dimension: 'bg-purple-500/15 text-purple-400 border-purple-500/30',
  }
  return (
    <span className={`inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold border ${styles[type] || styles.neutral}`}>
      {label}
    </span>
  )
}

// ── Styled tooltip wrapper — replaces native browser title= tooltip ───────────
function TooltipBox({ text, children }) {
  const [show, setShow] = useState(false)
  return (
    <div 
      className="relative w-full h-full" 
      onMouseEnter={() => setShow(true)} 
      onMouseLeave={() => setShow(false)}
      style={{ display: 'flex', width: '100%', height: '100%' }}
    >
      {children}
      {show && (
        <div className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 z-50 pointer-events-none"
          style={{ minWidth: 200, maxWidth: 280 }}>
          <div className="px-3 py-2 rounded-lg text-xs leading-snug text-center"
            style={{
              background: 'var(--surface-3)',
              border: '1px solid var(--border)',
              color: 'var(--text-secondary)',
              boxShadow: '0 4px 16px rgba(0,0,0,0.4)',
            }}>
            {text}
          </div>
          {/* Arrow */}
          <div className="absolute left-1/2 -translate-x-1/2 -bottom-1.5 w-3 h-3 rotate-45"
            style={{ background: 'var(--surface-3)', borderRight: '1px solid var(--border)', borderBottom: '1px solid var(--border)' }} />
        </div>
      )}
    </div>
  )
}

// ── Score gauge ───────────────────────────────────────────────────────────────
function ScoreGauge({ score }) {
  const pct = Math.round((score || 0) * 100)
  const color = pct >= 60 ? '#22c55e' : pct >= 30 ? '#f59e0b' : '#ef4444'
  return (
    <div className="flex flex-col items-center">
      <svg width="150" height="95" viewBox="0 0 150 95">
        <path d="M 15 85 A 60 60 0 1 1 135 85" fill="none" stroke="var(--surface-3)" strokeWidth="11" strokeLinecap="round" />
        <path d="M 15 85 A 60 60 0 1 1 135 85" fill="none" stroke={color} strokeWidth="11" strokeLinecap="round"
          strokeDasharray={`${(pct / 100) * 188.5} 188.5`}
          style={{ transition: 'stroke-dasharray 1s ease-out' }} />
        <text x="75" y="82" textAnchor="middle" fontSize="20" fontWeight="bold" fill={color} fontFamily="JetBrains Mono">{pct}%</text>
      </svg>
    </div>
  )
}

// ── Expandable section ────────────────────────────────────────────────────────
function ExpandableSection({ title, icon: Icon, children, defaultOpen = false, accent }) {
  const [open, setOpen] = useState(defaultOpen)
  return (
    <div className="rounded-xl overflow-hidden" style={{ background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
      <button className="w-full flex items-center justify-between px-5 py-4" onClick={() => setOpen(o => !o)}>
        <div className="flex items-center gap-3">
          {Icon && <Icon size={15} style={{ color: accent || 'var(--amber-primary)' }} />}
          <span className="text-sm font-semibold text-left" style={{ color: 'var(--text-primary)' }}>{title}</span>
        </div>
        {open ? <ChevronDown size={14} style={{ color: 'var(--text-muted)' }} /> : <ChevronRight size={14} style={{ color: 'var(--text-muted)' }} />}
      </button>
      {open && <div className="px-5 pb-5 border-t" style={{ borderColor: 'var(--border)' }}>
        <div className="pt-4">{children}</div>
      </div>}
    </div>
  )
}

// ── Verdict Card ─────────────────────────────────────────────────────────────
function VerdictCard({ verdict }) {
  if (!verdict) return null

  const isProceed = verdict.final_verdict === 'Proceed'
  const confidence = verdict.confidence_level || 'Medium'

  const verdictColor = isProceed ? '#22c55e' : '#ef4444'
  const verdictBg = isProceed ? 'rgba(34,197,94,0.07)' : 'rgba(239,68,68,0.07)'
  const verdictBorder = isProceed ? 'rgba(34,197,94,0.3)' : 'rgba(239,68,68,0.3)'

  const confidenceColors = {
    High:   { color: '#f59e0b', bg: 'rgba(245,158,11,0.12)', border: 'rgba(245,158,11,0.3)' },
    Medium: { color: '#60a5fa', bg: 'rgba(96,165,250,0.12)', border: 'rgba(96,165,250,0.3)' },
    Low:    { color: '#a78bfa', bg: 'rgba(167,139,250,0.12)', border: 'rgba(167,139,250,0.3)' },
  }
  const conf = confidenceColors[confidence] || confidenceColors.Medium

  return (
    <div className="rounded-2xl overflow-hidden animate-float-in"
      style={{ border: `1px solid ${verdictBorder}`, background: verdictBg }}>
      {/* Top strip */}
      <div className="h-1 w-full" style={{ background: `linear-gradient(90deg, ${verdictColor}, transparent)` }} />

      <div className="px-6 py-5 flex items-start gap-6">

        {/* Verdict icon */}
        <div className="w-14 h-14 rounded-2xl flex items-center justify-center shrink-0"
          style={{ background: isProceed ? 'rgba(34,197,94,0.12)' : 'rgba(239,68,68,0.12)', border: `1px solid ${verdictBorder}` }}>
          {isProceed
            ? <CheckCircle size={26} color="#22c55e" />
            : <XCircle size={26} color="#ef4444" />}
        </div>

        {/* Main content */}
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-3 flex-wrap mb-3">
            <div>
              <p className="text-xs  uppercase tracking-widest mb-0.5" style={{ color: 'var(--text-muted)' }}>
                Final Verdict
              </p>
              <h3 className=" text-2xl font-bold" style={{ color: verdictColor }}>
                {verdict.final_verdict || 'N/A'}
              </h3>
            </div>
            {/* Confidence pill */}
            <div className="px-3 py-1.5 rounded-full text-xs font-semibold  ml-2"
              style={{ background: conf.bg, border: `1px solid ${conf.border}`, color: conf.color }}>
              {confidence} Confidence
            </div>
          </div>

          <div className="grid grid-cols-2 gap-4">
            {/* Primary reason */}
            <div className="rounded-xl px-4 py-3" style={{ background: 'var(--surface-3)', border: '1px solid var(--border)' }}>
              <p className="text-xs  uppercase tracking-wider mb-1" style={{ color: 'var(--text-muted)' }}>
                Primary Reason
              </p>
              <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                {verdict.primary_reason || 'N/A'}
              </p>
            </div>
            {/* Confidence reasoning */}
            <div className="rounded-xl px-4 py-3" style={{ background: 'var(--surface-3)', border: '1px solid var(--border)' }}>
              <p className="text-xs  uppercase tracking-wider mb-1" style={{ color: 'var(--text-muted)' }}>
                Confidence Basis
              </p>
              <p className="text-sm leading-snug" style={{ color: 'var(--text-secondary)' }}>
                {verdict.confidence_reasoning || 'N/A'}
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  )
}

// ── Outreach Sequence Section ─────────────────────────────────────────────────
function OutreachSection({ orgName, outreach, addToast }) {
  const [data, setData] = useState(null)
  const [loading, setLoading] = useState(true)
  const [activeDM, setActiveDM] = useState(0)
  const [activeEmail, setActiveEmail] = useState(0)
  const [copied, setCopied] = useState(null)

  useEffect(() => {
    if (!outreach?.drafted) { setLoading(false); return }
    fetch(`/api/outreach/${encodeURIComponent(orgName)}`)
      .then(r => r.json())
      .then(d => setData(d))
      .catch(() => setData(null))
      .finally(() => setLoading(false))
  }, [orgName, outreach])

  const handleCopy = (subject, body, key) => {
    const text = `Subject: ${subject}\n\n${body}`
    navigator.clipboard.writeText(text).then(() => {
      setCopied(key)
      addToast('success', 'Email copied to clipboard.')
      setTimeout(() => setCopied(null), 2000)
    })
  }

  if (!outreach?.drafted) {
    return (
      <div className="rounded-2xl p-5 animate-float-in"
        style={{ animationDelay: '0.24s', background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl flex items-center justify-center shrink-0"
            style={{ background: 'var(--surface-3)', border: '1px solid var(--border)' }}>
            <Mail size={16} style={{ color: 'var(--text-muted)' }} />
          </div>
          <div>
            <p className="text-sm font-semibold" style={{ color: 'var(--text-muted)' }}>
              Outreach Sequence — Not Generated
            </p>
            <p className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
              {outreach?.skip_reason || 'Lead did not qualify — outreach drafting skipped.'}
            </p>
          </div>
        </div>
      </div>
    )
  }

  if (loading) {
    return (
      <div className="rounded-2xl p-5 animate-float-in"
        style={{ animationDelay: '0.24s', background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
        <div className="flex items-center gap-3">
          <Mail size={14} style={{ color: 'var(--amber-primary)' }} />
          <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
            Loading outreach sequences...
          </span>
        </div>
      </div>
    )
  }

  const dms = data?.decision_makers || []

  if (!data || dms.length === 0) {
    return (
      <div className="rounded-2xl p-5 animate-float-in"
        style={{ animationDelay: '0.24s', background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
        <div className="flex items-center gap-3">
          <Mail size={14} style={{ color: '#f59e0b' }} />
          <span className="text-sm" style={{ color: 'var(--text-secondary)' }}>
            Outreach was drafted but could not be parsed. Download the file to view it.
          </span>
        </div>
      </div>
    )
  }

  const dmColors = ['#f59e0b', '#60a5fa']
  const emailTypeLabel = { intro: 'Intro', follow_up: 'Follow-up', soft_close: 'Soft Close' }
  const currentDM = dms[activeDM] || {}
  const currentEmails = currentDM.emails || []
  const currentEmail = currentEmails[activeEmail] || {}

  return (
    <div className="rounded-2xl overflow-hidden animate-float-in"
      style={{ animationDelay: '0.24s', border: '1px solid rgba(34,197,94,0.3)' }}>

      {/* Header */}
      <div className="px-5 py-4 flex items-center justify-between"
        style={{ background: 'rgba(34,197,94,0.06)', borderBottom: '1px solid rgba(34,197,94,0.2)' }}>
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl flex items-center justify-center shrink-0"
            style={{ background: 'rgba(34,197,94,0.12)', border: '1px solid rgba(34,197,94,0.3)' }}>
            <Mail size={16} color="#22c55e" />
          </div>
          <div>
            <p className="text-sm font-bold" style={{ color: '#22c55e' }}>
              Outreach Sequences — {dms.length} Decision-Maker Tracks
            </p>
            <p className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
              {dms.length} roles · 3 emails each · Role-specific · Draft — review before sending
            </p>
          </div>
        </div>
        <span className="text-xs px-2.5 py-1 rounded-full font-semibold"
          style={{ background: 'rgba(34,197,94,0.12)', color: '#22c55e', border: '1px solid rgba(34,197,94,0.3)' }}>
          DRAFT
        </span>
      </div>

      {/* Outreach strategy note */}
      {data.outreach_strategy && (
        <div className="px-5 py-3 flex items-start gap-2"
          style={{ background: 'var(--surface-3)', borderBottom: '1px solid var(--border)' }}>
          <Zap size={12} className="shrink-0 mt-0.5" style={{ color: 'var(--amber-primary)' }} />
          <p className="text-xs leading-relaxed" style={{ color: 'var(--text-secondary)' }}>
            <span className="font-semibold" style={{ color: 'var(--amber-primary)' }}>Strategy: </span>
            {data.outreach_strategy}
          </p>
        </div>
      )}

      {/* Decision-maker selector */}
      <div className="flex border-b" style={{ background: 'var(--surface-2)', borderColor: 'var(--border)' }}>
        {dms.map((dm, i) => (
          <button key={i}
            onClick={() => { setActiveDM(i); setActiveEmail(0) }}
            className="flex-1 px-4 py-3 text-left transition-all"
            style={{
              background: activeDM === i ? 'var(--surface-3)' : 'transparent',
              borderBottom: activeDM === i ? `2px solid ${dmColors[i]}` : '2px solid transparent',
            }}>
            <p className="text-xs font-bold truncate"
              style={{ color: activeDM === i ? dmColors[i] : 'var(--text-muted)' }}>
              {dm.role_title || `Decision Maker ${i + 1}`}
            </p>
            <p className="text-xs mt-0.5 truncate"
              style={{ color: 'var(--text-muted)', fontSize: '10px' }}>
              {dm.role_rationale
                ? dm.role_rationale.length > 55
                  ? dm.role_rationale.slice(0, 55) + '…'
                  : dm.role_rationale
                : '3-email sequence'}
            </p>
          </button>
        ))}
      </div>

      {/* Email tabs for current DM */}
      <div className="flex border-b px-5 gap-1"
        style={{ background: 'var(--surface-2)', borderColor: 'var(--border)' }}>
        {currentEmails.map((email, i) => (
          <button key={i}
            onClick={() => setActiveEmail(i)}
            className="px-3 py-2.5 text-xs font-semibold transition-all"
            style={{
              color: activeEmail === i ? dmColors[activeDM] : 'var(--text-muted)',
              borderBottom: activeEmail === i ? `2px solid ${dmColors[activeDM]}` : '2px solid transparent',
              marginBottom: '-1px',
            }}>
            {`Email ${email.email_number || i + 1}`}
            <span className="ml-1.5 text-xs font-normal" style={{ color: 'var(--text-muted)', fontSize: '9px' }}>
              {emailTypeLabel[email.email_type] || email.email_type}
            </span>
          </button>
        ))}
      </div>

      {/* Email content */}
      <div className="p-5" style={{ background: 'var(--surface-2)' }}>
        <div className="flex items-start justify-between gap-3 mb-4">
          <div className="flex-1">
            <p className="text-xs uppercase tracking-wider mb-1" style={{ color: 'var(--text-muted)' }}>
              Subject
            </p>
            <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
              {currentEmail.subject || '—'}
            </p>
          </div>
          <button
            onClick={() => handleCopy(currentEmail.subject, currentEmail.body, `${activeDM}-${activeEmail}`)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold shrink-0 transition-all"
            style={{
              background: copied === `${activeDM}-${activeEmail}` ? 'rgba(34,197,94,0.15)' : 'var(--surface-3)',
              color: copied === `${activeDM}-${activeEmail}` ? '#22c55e' : 'var(--text-muted)',
              border: `1px solid ${copied === `${activeDM}-${activeEmail}` ? 'rgba(34,197,94,0.4)' : 'var(--border)'}`,
            }}>
            {copied === `${activeDM}-${activeEmail}`
              ? <><Check size={11} /> Copied</>
              : <><Copy size={11} /> Copy Email</>}
          </button>
        </div>

        <div className="rounded-xl p-4" style={{ background: 'var(--surface-3)', border: '1px solid var(--border)' }}>
          <p className="text-xs uppercase tracking-wider mb-3" style={{ color: 'var(--text-muted)' }}>Body</p>
          <p className="text-sm leading-relaxed whitespace-pre-wrap"
            style={{ color: 'var(--text-secondary)', lineHeight: 1.8 }}>
            {currentEmail.body || '—'}
          </p>
        </div>

        <p className="text-xs mt-3 text-center" style={{ color: 'var(--text-muted)' }}>
          ⚠ AI-generated draft · Personalise and verify all claims before sending
        </p>
      </div>
    </div>
  )
}

// ── Null / empty state ────────────────────────────────────────────────────────
function EmptyState({ orgName }) {
  return (
    <div className="min-h-screen flex items-center justify-center" style={{ background: 'var(--surface)' }}>
      <div className="text-center animate-float-in max-w-md mx-8">
        <div className="w-16 h-16 rounded-2xl flex items-center justify-center mx-auto mb-6"
          style={{ background: 'rgba(239,68,68,0.1)', border: '1px solid rgba(239,68,68,0.3)' }}>
          <AlertCircle size={30} color="#ef4444" />
        </div>
        <h2 className=" text-2xl font-bold mb-3" style={{ color: 'var(--text-primary)' }}>
          No Results Available
        </h2>
        <p className="text-sm mb-2" style={{ color: 'var(--text-secondary)' }}>
          The pipeline for <span className="" style={{ color: 'var(--amber-primary)' }}>{orgName}</span> did not produce output.
        </p>
        <p className="text-xs mb-8" style={{ color: 'var(--text-muted)' }}>
          Check <span className="">error_log.json</span> in your project root for details.
        </p>
        <button onClick={() => window.location.reload()}
          className="flex items-center gap-2 px-6 py-3 rounded-xl text-sm font-semibold mx-auto btn-shimmer"
          style={{ background: 'linear-gradient(135deg, var(--amber-primary), var(--amber-deep))', color: 'var(--surface)' }}>
          <RefreshCw size={15} /> Start New Analysis
        </button>
      </div>
    </div>
  )
}

// ── Main results dashboard ────────────────────────────────────────────────────
export default function ResultsDashboard({ orgName, pipelineOutput, isFailed, addToast,principalCompanyName }) {
  const [generatingPdf, setGeneratingPdf] = useState(false)
  const [recoveryInfo, setRecoveryInfo] = useState(null)

  if (!pipelineOutput) return <EmptyState orgName={orgName} />

  const lead = pipelineOutput?.lead || {}
  const scores = pipelineOutput?.scores || {}
  const badges = pipelineOutput?.badges || []
  const crm = pipelineOutput?.crm || {}
  const report = pipelineOutput?.report_summary || {}
  const timeline = pipelineOutput?.timeline || []
  const breakdown = scores?.reasoning_breakdown || {}
  const verdict = pipelineOutput?.verdict || null
  const outreach = pipelineOutput?.outreach || null
  const isSuccess = !isFailed && pipelineOutput?.status === 'success'
  const crmSuccess = crm?.status === 'success'

  // Check for error recovery on mount — if a prior run failed but this run succeeded,
  // the api returns has_recovery=true and the recovered_errors list
  useEffect(() => {
    if (!isSuccess) return
    fetch(`/api/status/${encodeURIComponent(orgName)}`)
      .then(r => r.json())
      .then(data => {
        if (data.has_recovery && data.recovered_errors?.length > 0) {
          setRecoveryInfo(data.recovered_errors)
        }
      })
      .catch(() => {})
  }, [isSuccess, orgName])

  const radarData = Object.entries(breakdown).map(([key, val]) => ({
    dimension: key.replace('target_', '').replace(/_/g, ' ')
      .replace(/\b\w/g, l => l.toUpperCase()).split(' ').slice(0, 2).join(' '),
    value: Math.round(((typeof val === 'object' ? val.cosine_similarity : val) || 0) * 100),
    fullMark: 100,
  }))

  const barData = Object.entries(breakdown).map(([key, val]) => ({
    name: key.replace('target_', '').replace(/_/g, ' '),
    score: Math.round(((typeof val === 'object' ? val.cosine_similarity : val) || 0) * 100),
  }))

  const handleDownloadPDF = async () => {
    if (!isSuccess) { addToast('warning', 'PDF only available after successful pipeline completion.'); return }
    setGeneratingPdf(true)
    addToast('info', 'Generating PDF report...')
    try {
      await generatePDF(pipelineOutput, orgName,principalCompanyName)
      addToast('success', 'PDF downloaded successfully.')
    } catch (e) {
      addToast('error', `PDF failed: ${e.message}`)
    } finally {
      setGeneratingPdf(false)
    }
  }

  const handleDownloadFile = async (filename, label) => {
    try {
      const res = await fetch(`/api/download/${filename}`)
      if (!res.ok) { addToast('error', `${label} not found on server.`); return }
      const blob = await res.blob()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url; a.download = filename; a.click()
      URL.revokeObjectURL(url)
      addToast('success', `${label} downloaded.`)
    } catch {
      addToast('error', `Failed to download ${label}. Is Flask running?`)
    }
  }

  return (
    <div className="min-h-screen flex flex-col" style={{ background: 'var(--surface)' }}>

      {/* Sticky header */}
      <header className="px-8 py-4 flex items-center justify-between border-b sticky top-0 z-20"
        style={{ borderColor: 'var(--border)', background: 'rgba(12,11,8,0.95)', backdropFilter: 'blur(12px)' }}>
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg flex items-center justify-center btn-shimmer"
            style={{ background: 'var(--amber-primary)' }}>
            <span className="text-black font-bold text-sm ">EDGE</span>
          </div>
          <h1 className=" text-xl font-semibold gradient-text">B2B Compatibility Engine</h1>
        </div>
        <div className="flex items-center gap-3">
          <div className={`flex items-center gap-2 px-3 py-1.5 rounded-lg text-sm font-semibold`}
            style={{
              background: isSuccess ? 'rgba(34,197,94,0.08)' : 'rgba(239,68,68,0.08)',
              border: `1px solid ${isSuccess ? 'rgba(34,197,94,0.3)' : 'rgba(239,68,68,0.3)'}`,
              color: isSuccess ? '#22c55e' : '#ef4444',
            }}>
            {isSuccess ? <CheckCircle size={14} /> : <XCircle size={14} />}
            {isSuccess ? 'Complete' : 'Partial Results'}
          </div>
          <span className="text-sm  px-3 py-1.5 rounded-lg"
            style={{ background: 'var(--surface-3)', color: 'var(--text-secondary)', border: '1px solid var(--border)' }}>
            {orgName}
          </span>
          <button onClick={() => window.location.reload()}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-sm font-semibold transition-all"
            style={{ background: 'var(--surface-3)', color: 'var(--text-muted)', border: '1px solid var(--border)' }}>
            <RefreshCw size={13} /> New
          </button>
        </div>
      </header>

      <div className="flex-1 px-8 py-7 max-w-7xl mx-auto w-full space-y-5">

        {/* Partial failure banner */}
        {isFailed && (
          <div className="rounded-xl p-4 flex items-start gap-3 animate-float-in"
            style={{ background: 'rgba(239,68,68,0.07)', border: '1px solid rgba(239,68,68,0.3)' }}>
            <AlertCircle size={16} color="#ef4444" className="mt-0.5 shrink-0" />
            <div>
              <p className="text-sm font-semibold text-red-400">Partial Results — Pipeline Terminated Early</p>
              <p className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                Showing available data. Download the error log for full diagnostics.
              </p>
            </div>
          </div>
        )}

        {/* Recovery banner — shown when a prior run failed but this run succeeded */}
        {recoveryInfo && recoveryInfo.length > 0 && isSuccess && (
          <div className="rounded-xl overflow-hidden animate-float-in"
            style={{ border: '1px solid rgba(34,197,94,0.35)' }}>
            <div className="px-4 py-3 flex items-center justify-between"
              style={{ background: 'rgba(34,197,94,0.08)' }}>
              <div className="flex items-center gap-3">
                <div className="w-8 h-8 rounded-full flex items-center justify-center shrink-0"
                  style={{ background: 'rgba(34,197,94,0.15)', border: '1px solid rgba(34,197,94,0.4)' }}>
                  <CheckCircle size={16} color="#22c55e" />
                </div>
                <div>
                  <p className="text-sm font-bold text-green-400">
                    Error Recovered — Pipeline Completed Successfully
                  </p>
                  <p className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>
                    {recoveryInfo.length} error{recoveryInfo.length > 1 ? 's' : ''} occurred
                    in a prior run but were fully recovered. Full audit trail preserved in error log.
                  </p>
                </div>
              </div>
              <button
                onClick={() => handleDownloadFile('error_log.json', 'Error Log')}
                className="flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold shrink-0 transition-all"
                style={{ background: 'rgba(34,197,94,0.12)', color: '#22c55e', border: '1px solid rgba(34,197,94,0.3)' }}>
                <Download size={12} /> View Audit Trail
              </button>
            </div>
            {/* Recovered error details — collapsed summary */}
            <div className="px-4 py-3" style={{ background: 'var(--surface-2)' }}>
              <p className="text-xs  uppercase tracking-wider mb-2" style={{ color: 'var(--text-muted)' }}>
                Recovered Errors
              </p>
              <div className="flex flex-col gap-1.5">
                {recoveryInfo.slice(0, 3).map((err, i) => (
                  <div key={i} className="flex items-start gap-3 px-3 py-2.5 rounded-lg"
                    style={{ background: 'var(--surface-3)', border: '1px solid var(--border)' }}>
                    <CheckCircle size={12} color="#22c55e" className="shrink-0 mt-0.5" />
                    <div className="flex-1 min-w-0">
                      <p className="text-xs  mb-0.5" style={{ color: 'var(--text-muted)' }}>
                        {err.stage}
                      </p>
                      <p className="text-xs leading-snug break-words" style={{ color: 'var(--text-secondary)' }}>
                        {err.error_message}
                      </p>
                    </div>
                    <span className="text-xs px-2 py-0.5 rounded-full  shrink-0 self-start mt-0.5"
                      style={{ background: 'rgba(34,197,94,0.12)', color: '#22c55e', border: '1px solid rgba(34,197,94,0.3)' }}>
                      {err.error_status?.replace(/_/g, ' ')}
                    </span>
                  </div>
                ))}
                {recoveryInfo.length > 3 && (
                  <p className="text-xs  text-center mt-1" style={{ color: 'var(--text-muted)' }}>
                    +{recoveryInfo.length - 3} more — see error_log.json
                  </p>
                )}
              </div>
            </div>
          </div>
        )}

        {/* ── VERDICT CARD — hero position ── */}
        {verdict && <VerdictCard verdict={verdict} />}

        {/* ── TOP ROW ── */}
        <div className="grid grid-cols-3 gap-5 animate-float-in" style={{ animationDelay: '0.05s' }}>

          {/* Lead card */}
          <div className="col-span-1 rounded-2xl p-5 amber-glow"
            style={{ background: 'var(--surface-2)', border: '1px solid var(--border-strong)' }}>
            <div className="flex items-center gap-2 mb-3">
              <Building2 size={14} style={{ color: 'var(--amber-primary)' }} />
              <span className="text-xs  uppercase tracking-widest" style={{ color: 'var(--text-muted)' }}>Lead Summary</span>
            </div>
            <h2 className=" text-2xl font-bold mb-1 gradient-text">{lead.name || orgName}</h2>
            <p className="text-xs mb-4" style={{ color: 'var(--text-muted)' }}>B2B Compatibility Evaluation</p>
            <div className="space-y-2.5">
              {[
                {
                  label: 'Classification', value: lead.classification || 'N/A',
                  color: lead.classification === 'Pre-Qualified' ? '#22c55e' : '#ef4444',
                  bg: lead.classification === 'Pre-Qualified' ? 'rgba(34,197,94,0.12)' : 'rgba(239,68,68,0.12)',
                },
                { label: 'Rating', value: lead.rating || 'N/A', color: 'var(--amber-primary)', bg: 'var(--amber-glow)' },
              ].map(item => (
                <div key={item.label} className="flex justify-between items-center">
                  <span className="text-xs" style={{ color: 'var(--text-muted)' }}>{item.label}</span>
                  <span className="text-xs font-semibold px-2.5 py-1 rounded-full"
                    style={{ background: item.bg, color: item.color }}>{item.value}</span>
                </div>
              ))}
              {lead.crm_lead_id && (
                <div className="flex justify-between items-center">
                  <span className="text-xs" style={{ color: 'var(--text-muted)' }}>CRM Lead ID</span>
                  <span className="text-xs " style={{ color: 'var(--text-secondary)' }}>
                    #{String(lead.crm_lead_id).slice(-8)}
                  </span>
                </div>
              )}
            </div>
          </div>

          {/* Score gauge */}
          <div className="col-span-1 rounded-2xl p-5 flex flex-col items-center justify-center"
            style={{ background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
            <span className="text-xs  uppercase tracking-widest mb-2" style={{ color: 'var(--text-muted)' }}>
              Compatibility Score
            </span>
            <ScoreGauge score={scores.reviewed_score} />
            <div className="flex gap-5 mt-2 text-center">
              {[
                { label: 'Primary', val: scores.initial_score, color: 'var(--text-secondary)' },
                { label: 'Delta', val: scores.delta, color: (scores.delta || 0) >= 0 ? '#22c55e' : '#ef4444', prefix: (scores.delta || 0) >= 0 ? '+' : '' },
                { label: 'Reviewed', val: scores.reviewed_score, color: 'var(--amber-primary)' },
              ].map(s => (
                <div key={s.label}>
                  <p className="text-xs" style={{ color: 'var(--text-muted)' }}>{s.label}</p>
                  <p className="text-sm  font-bold" style={{ color: s.color }}>
                    {s.prefix || ''}{Math.round((s.val || 0) * 100)}%
                  </p>
                </div>
              ))}
            </div>
          </div>

          {/* Badges + next action */}
          <div className="col-span-1 rounded-2xl p-5" style={{ background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
            <div className="flex items-center gap-2 mb-3">
              <Target size={14} style={{ color: 'var(--amber-primary)' }} />
              <span className="text-xs uppercase tracking-widest" style={{ color: 'var(--text-muted)' }}>Status Flags</span>
            </div>

            {/* ── Pipeline Outcome badges ── */}
            {badges.filter(b => b.type !== 'reviewed_dimension').length > 0 && (
              <div className="mb-3">
                <p className="text-xs uppercase tracking-wider mb-1.5" style={{ color: 'var(--text-muted)', fontSize: '9px', letterSpacing: '0.1em' }}>
                  Pipeline Outcome
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {badges.filter(b => b.type !== 'reviewed_dimension').map((b, i) => (
                    <Badge key={i} label={b.label} type={b.type} />
                  ))}
                </div>
              </div>
            )}

            {/* ── Governance-Reviewed Dimensions ── */}
            {badges.some(b => b.type === 'reviewed_dimension') && (
              <div className="mb-3 rounded-lg p-2.5" style={{ background: 'var(--surface-3)', border: '1px solid rgba(167,139,250,0.2)' }}>
                <div className="flex items-center gap-1.5 mb-1">
                  <Shield size={10} style={{ color: '#a78bfa' }} />
                  <p style={{ fontSize: '9px', letterSpacing: '0.1em', color: '#a78bfa', textTransform: 'uppercase' }}>
                    Governance-Reviewed Dimensions
                  </p>
                </div>
                <p className="text-xs mb-2 leading-snug" style={{ color: 'var(--text-muted)', fontSize: '10px' }}>
                  Dimensions where the multi-agent audit layer found the automated score to be mis-weighted and applied a calibrated adjustment.
                </p>
                <div className="flex flex-wrap gap-1.5">
                  {badges.filter(b => b.type === 'reviewed_dimension').map((b, i) => (
                    <Badge key={i} label={b.label} type={b.type} />
                  ))}
                </div>
              </div>
            )}

            {badges.length === 0 && (
              <p className="text-xs mb-3" style={{ color: 'var(--text-muted)' }}>No flags</p>
            )}

            <div className="rounded-xl p-3" style={{ background: 'var(--surface-3)', border: '1px solid var(--border)' }}>
              <div className="flex items-center gap-1.5 mb-1">
                <Zap size={11} style={{ color: 'var(--amber-primary)' }} />
                <p className="text-xs uppercase tracking-widest" style={{ color: 'var(--amber-primary)' }}>Next Action</p>
              </div>
              <p className="text-sm font-semibold leading-snug" style={{ color: 'var(--text-primary)' }}>
                {pipelineOutput?.next_action || 'N/A'}
              </p>
            </div>
          </div>
        </div>

        {/* ── CHARTS ── */}
        {radarData.length > 0 && (
          <div className="grid grid-cols-2 gap-5 animate-float-in" style={{ animationDelay: '0.1s' }}>
            <div className="rounded-2xl p-5" style={{ background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
              <div className="flex items-center gap-2 mb-4">
                <BarChart3 size={14} style={{ color: 'var(--amber-primary)' }} />
                <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>Dimension Radar</span>
              </div>
              <ResponsiveContainer width="100%" height={190}>
                <RadarChart data={radarData}>
                  <PolarGrid stroke="rgba(245,158,11,0.1)" />
                  <PolarAngleAxis dataKey="dimension" tick={{ fill: '#6b7280', fontSize: 9 }} />
                  <Radar name="Lead Score" dataKey="value" stroke="var(--amber-primary)" fill="var(--amber-primary)" fillOpacity={0.15} />
                  <Tooltip
                    cursor={false}
                    contentStyle={{
                      background: '#1a1a1a',
                      border: '1px solid #2f2f2f',
                      borderRadius: 8,
                      padding: '8px 12px',
                      boxShadow: '0 4px 24px rgba(0,0,0,0.5)',
                    }}
                    labelStyle={{ color: '#9ca3af', fontSize: 11, fontFamily: 'monospace' }}
                    itemStyle={{ color: '#e5e7eb', fontSize: 12, fontWeight: 600 }}
                    formatter={v => [`${v}%`, 'Lead Score']}
                  />
                </RadarChart>
              </ResponsiveContainer>
            </div>
            <div className="rounded-2xl p-5" style={{ background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
              <div className="flex items-center gap-2 mb-4">
                <TrendingUp size={14} style={{ color: 'var(--amber-primary)' }} />
                <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>Lead Score by Dimension</span>
              </div>
              <ResponsiveContainer width="100%" height={190}>
                <BarChart data={barData} margin={{ bottom: 28 }}>
                  <XAxis
                    dataKey="name"
                    tick={{ fill: '#6b7280', fontSize: 7.5 }}
                    angle={-25}
                    textAnchor="end"
                    interval={0}
                    axisLine={{ stroke: '#2a2a2a' }}
                    tickLine={false}
                  />
                  <YAxis
                    tick={{ fill: '#6b7280', fontSize: 9 }}
                    domain={[0, 100]}
                    axisLine={{ stroke: '#2a2a2a' }}
                    tickLine={false}
                  />
                  <Tooltip
                    cursor={{ fill: 'rgba(255,255,255,0.04)' }}
                    contentStyle={{
                      background: '#1a1a1a',
                      border: '1px solid #2f2f2f',
                      borderRadius: 8,
                      padding: '8px 12px',
                      boxShadow: '0 4px 24px rgba(0,0,0,0.5)',
                    }}
                    labelStyle={{ color: '#9ca3af', fontSize: 11, fontFamily: 'monospace', marginBottom: 4 }}
                    itemStyle={{ color: '#e5e7eb', fontSize: 12, fontWeight: 600 }}
                    formatter={v => [`${v}%`, 'Lead Score']}
                  />
                  <Bar dataKey="score" radius={[4, 4, 0, 0]} maxBarSize={32}>
                    {barData.map((d, i) => (
                      <Cell key={i} fill={d.score >= 60 ? '#22c55e' : d.score >= 30 ? '#f59e0b' : '#ef4444'} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {/* ── DIMENSION TABLE ── */}
        {Object.keys(breakdown).length > 0 && (
          <div className="rounded-2xl overflow-hidden animate-float-in" style={{ animationDelay: '0.13s', border: '1px solid var(--border)' }}>
            <div className="px-5 py-4 flex items-center gap-2"
              style={{ background: 'var(--surface-2)', borderBottom: '1px solid var(--border)' }}>
              <Shield size={14} style={{ color: 'var(--amber-primary)' }} />
              <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>
                Compatibility Dimension Breakdown
              </span>
              <span className="text-xs  ml-auto" style={{ color: 'var(--text-muted)' }}>
                AI Scoring Engine
              </span>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr style={{ background: 'var(--surface-3)' }}>
                    {['Dimension', 'Company Fields', 'Lead Score', 'Weight', 'Weighted Score'].map(h => (
                      <th key={h} className="px-4 py-2.5 text-left text-xs  uppercase tracking-wide"
                        style={{ color: 'var(--text-muted)', borderBottom: '1px solid var(--border)' }}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(breakdown).map(([dim, data], i) => {
                    const cosine = typeof data === 'object' ? data.cosine_similarity : data
                    const weight = typeof data === 'object' ? data.weight : null
                    const weighted = typeof data === 'object' ? data.weighted_score : null
                    const fields = typeof data === 'object' && data.company_fields_used
                      ? data.company_fields_used.join(', ') : '—'
                    const simPct = Math.round((parseFloat(cosine) || 0) * 100)
                    return (
                      <tr key={dim} style={{ background: i % 2 === 0 ? 'var(--surface-2)' : 'var(--surface-3)', borderBottom: '1px solid var(--border)' }}>
                        <td className="px-4 py-3 text-xs font-semibold" style={{ color: 'var(--text-primary)' }}>
                          {dim.replace('target_', '').replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase())}
                        </td>
                        <td className="px-4 py-3 text-xs " style={{ color: 'var(--text-primary)', maxWidth: 160 }}>
                          <span className="block">{
                            typeof data === 'object' && data.company_fields_used
                              ? data.company_fields_used
                                  .map(f => f.replace(/_/g, ' ').replace(/\b\w/g, l => l.toUpperCase()))
                                  .join(', ')
                              : '—'
                          }</span>
                        </td>
                        <td className="px-4 py-3">
                          <div className="flex items-center gap-2">
                            <div className="w-14 h-1.5 rounded-full overflow-hidden" style={{ background: 'var(--surface-4)' }}>
                              <div className="h-full rounded-full transition-all duration-700"
                                style={{ width: `${simPct}%`, background: simPct >= 60 ? '#22c55e' : simPct >= 30 ? '#f59e0b' : '#ef4444' }} />
                            </div>
                            <span className="text-xs  font-bold"
                              style={{ color: simPct >= 60 ? '#22c55e' : simPct >= 30 ? '#f59e0b' : '#ef4444' }}>
                              {simPct}%
                            </span>
                          </div>
                        </td>
                        <td className="px-4 py-3 text-xs " style={{ color: 'var(--text-secondary)' }}>
                          {weight != null ? `${Math.round(weight * 100)}%` : '—'}
                        </td>
                        <td className="px-4 py-3 text-xs  font-bold" style={{ color: 'var(--amber-primary)' }}>
                          {weighted != null ? `${(weighted * 100).toFixed(2)}%` : '—'}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            {scores.adjustment_note && (
              <div className="px-5 py-4 border-t" style={{ borderColor: 'var(--border)', background: 'var(--surface-2)' }}>
                <div className="flex items-center gap-2 mb-2">
                  <Shield size={12} style={{ color: '#a78bfa' }} />
                  <span className="text-xs font-semibold uppercase tracking-wider" style={{ color: '#a78bfa' }}>
                    Governance Audit Reasoning
                  </span>
                </div>
                <p className="text-sm leading-relaxed" style={{ color: 'var(--text-secondary)', lineHeight: 1.7 }}>
                  {cleanNote(scores.adjustment_note)}
                </p>
              </div>
            )}
          </div>
        )}

        {/* ── REPORT NARRATIVES ── */}
        <div className="grid grid-cols-2 gap-5 items-start animate-float-in" style={{ animationDelay: '0.16s' }}>
          <ExpandableSection title="Principal Company Profile" icon={Building2} defaultOpen={true}>
            <p className="text-sm leading-relaxed" style={{ color: 'var(--text-secondary)', lineHeight: 1.75 }}>
              {cleanNote(report.principal_company_summary) || <span style={{ color: 'var(--text-muted)' }}>Not available</span>}
            </p>
          </ExpandableSection>
          <ExpandableSection title="Target Client Profile" icon={Users} defaultOpen={true}>
            <p className="text-sm leading-relaxed" style={{ color: 'var(--text-secondary)', lineHeight: 1.75 }}>
              {cleanNote(report.target_client_summary) || <span style={{ color: 'var(--text-muted)' }}>Not available</span>}
            </p>
          </ExpandableSection>
          <ExpandableSection title="Suitability Assessment" icon={Shield}>
            <p className="text-sm leading-relaxed" style={{ color: 'var(--text-secondary)', lineHeight: 1.75 }}>
              {cleanNote(report.suitability_statement) || <span style={{ color: 'var(--text-muted)' }}>Not available</span>}
            </p>
          </ExpandableSection>
          <ExpandableSection title="Strategic Positioning Note" icon={Target}>
            <p className="text-sm leading-relaxed" style={{ color: 'var(--text-secondary)', lineHeight: 1.75 }}>
              {cleanNote(report.positioning_note) || <span style={{ color: 'var(--text-muted)' }}>Not available</span>}
            </p>
          </ExpandableSection>
        </div>

        {/* ── CRM ── */}
        <div className="rounded-2xl overflow-hidden animate-float-in" style={{
          animationDelay: '0.22s',
          border: `1px solid ${crmSuccess ? 'rgba(34,197,94,0.35)' : 'rgba(239,68,68,0.35)'}`,
        }}>
          <div className="px-5 py-4 flex items-center justify-between"
            style={{ background: crmSuccess ? 'rgba(34,197,94,0.06)' : 'rgba(239,68,68,0.06)' }}>
            <div className="flex items-center gap-3">
              {crmSuccess ? <CheckCircle size={16} color="#22c55e" /> : <XCircle size={16} color="#ef4444" />}
              <div>
                <p className="text-sm font-bold" style={{ color: crmSuccess ? '#22c55e' : '#ef4444' }}>
                  Zoho CRM Integration
                </p>
                <p className="text-xs mt-0.5" style={{ color: 'var(--text-muted)' }}>{crm.ui_message || 'No CRM data'}</p>
              </div>
            </div>
            <button onClick={() => handleDownloadFile(`zoho_${orgName}.json`, 'CRM Record')}
              className="flex items-center gap-1.5 px-3 py-2 rounded-lg text-xs font-semibold transition-all"
              style={{ background: 'var(--surface-3)', color: 'var(--text-secondary)', border: '1px solid var(--border)' }}>
              <Download size={12} /> CRM Record
            </button>
          </div>
          <div className="px-5 py-4 grid grid-cols-4 gap-4" style={{ background: 'var(--surface-2)' }}>
            {[
              { label: 'Status', value: crm.status?.toUpperCase() },
              { label: 'Lead ID', value: crm.lead_id ? `#${String(crm.lead_id).slice(-8)}` : 'N/A' },
              { label: 'Lead Status', value: crm.lead_status },
              { label: 'Rating', value: crm.rating },
            ].map(item => (
              <div key={item.label}>
                <p className="text-xs  uppercase tracking-wide mb-1" style={{ color: 'var(--text-muted)' }}>{item.label}</p>
                <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>{item.value || 'N/A'}</p>
              </div>
            ))}
          </div>
        </div>

        {/* ── OUTREACH SEQUENCE ── */}
        {isSuccess && outreach !== null && (
          <OutreachSection orgName={orgName} outreach={outreach} addToast={addToast} />
        )}

        {/* ── TIMELINE ── */}
        {timeline.length > 0 && (
          <div className="rounded-2xl p-5 animate-float-in" style={{ animationDelay: '0.25s', background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
            <div className="flex items-center gap-2 mb-5">
              <Clock size={14} style={{ color: 'var(--amber-primary)' }} />
              <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>Execution Timeline</span>
            </div>
            <div className="flex items-start gap-0 overflow-x-auto pb-2">
              {timeline.map((item, i) => (
                <div key={i} className="flex items-center shrink-0">
                  <div className="flex flex-col items-center text-center w-32">
                    <div className="w-8 h-8 rounded-full flex items-center justify-center mb-2"
                      style={{ background: 'rgba(34,197,94,0.12)', border: '1.5px solid #22c55e' }}>
                      <CheckCircle size={13} color="#22c55e" />
                    </div>
                    <p className="text-xs font-semibold leading-tight mb-1 px-1" style={{ color: 'var(--text-primary)' }}>
                      {item.stage}
                    </p>
                    <p className="text-xs " style={{ color: 'var(--text-muted)' }}>
                      {item.timestamp ? new Date(item.timestamp).toLocaleTimeString() : ''}
                    </p>
                  </div>
                  {i < timeline.length - 1 && (
                    <div className="w-6 h-px shrink-0" style={{ background: 'rgba(34,197,94,0.4)' }} />
                  )}
                </div>
              ))}
            </div>
          </div>
        )}

        {/* ── DOWNLOADS ── */}
        {/* ── DOWNLOADS ── */}
<div className="rounded-2xl p-5 animate-float-in" style={{ animationDelay: '0.28s', background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
  <div className="flex items-center gap-2 mb-5">
    <Download size={14} style={{ color: 'var(--amber-primary)' }} />
    <span className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>Downloads</span>
  </div>
  <div className={`grid gap-3 ${isSuccess && outreach?.drafted ? 'grid-cols-5' : 'grid-cols-4'}`}>
    {/* PDF Report Button */}
    <button onClick={handleDownloadPDF} disabled={!isSuccess || generatingPdf}
      className={`flex flex-col items-center gap-3 p-5 rounded-xl border transition-all duration-200 ${isSuccess ? 'cursor-pointer hover:border-amber-500/50' : 'opacity-40 cursor-not-allowed'} btn-shimmer`}
      style={{ background: 'var(--surface-3)', borderColor: isSuccess ? 'var(--border-strong)' : 'var(--border)' }}>
      <div className="w-10 h-10 rounded-xl flex items-center justify-center"
        style={{ background: isSuccess ? 'var(--amber-glow)' : 'var(--surface-4)' }}>
        <FileText size={19} style={{ color: isSuccess ? 'var(--amber-primary)' : 'var(--text-muted)' }} />
      </div>
      <div className="text-center">
        <p className="text-sm font-semibold" style={{ color: isSuccess ? 'var(--text-primary)' : 'var(--text-muted)' }}>
          {generatingPdf
            ? <span className="flex items-center gap-1 justify-center">Generating
                <span className="flex gap-0.5 ml-1">
                  <span className="typing-dot" /><span className="typing-dot" /><span className="typing-dot" />
                </span>
              </span>
            : 'Download Report'}
        </p>
        <p className="text-xs mt-1" style={{ color: 'var(--text-muted)' }}>PDF · 6 pages</p>
        {!isSuccess && <span className="text-xs mt-1 block " style={{ color: '#f87171' }}>Requires complete run</span>}
      </div>
    </button>

    {/* Tool Execution Log Button */}
    <button onClick={() => handleDownloadFile(`toollog_${orgName}.jsonl`, 'Tool Execution Log')}
      className="flex flex-col items-center gap-3 p-5 rounded-xl border cursor-pointer transition-all hover:border-amber-500/30"
      style={{ background: 'var(--surface-3)', borderColor: 'var(--border)' }}>
      <div className="w-10 h-10 rounded-xl flex items-center justify-center" style={{ background: 'var(--amber-glow)' }}>
        <Cpu size={19} style={{ color: 'var(--amber-primary)' }} />
      </div>
      <div className="text-center">
        <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>Tool Execution Log</p>
        <p className="text-xs mt-1" style={{ color: 'var(--text-muted)' }}>Agent · tool · output · JSONL</p>
      </div>
    </button>

    {/* Outreach Sequence Download — only shown for qualified leads */}
    {isSuccess && outreach?.drafted && (
      <button onClick={() => handleDownloadFile(`outreach_${orgName}.json`, 'Outreach Sequence')}
        className="flex flex-col items-center gap-3 p-5 rounded-xl border cursor-pointer transition-all hover:border-green-500/40"
        style={{ background: 'var(--surface-3)', borderColor: 'var(--border)' }}>
        <div className="w-10 h-10 rounded-xl flex items-center justify-center"
          style={{ background: 'rgba(34,197,94,0.1)' }}>
          <Mail size={19} style={{ color: '#22c55e' }} />
        </div>
        <div className="text-center">
          <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>Outreach Draft</p>
          <p className="text-xs mt-1" style={{ color: 'var(--text-muted)' }}>3-email sequence · JSON</p>
        </div>
      </button>
    )}

    {/* Audit Log Button */}
    <button onClick={() => handleDownloadFile(`state_${orgName}.json`, 'Audit Log')}
      className="flex flex-col items-center gap-3 p-5 rounded-xl border cursor-pointer transition-all hover:border-purple-500/40"
      style={{ background: 'var(--surface-3)', borderColor: 'var(--border)' }}>
      <div className="w-10 h-10 rounded-xl flex items-center justify-center" style={{ background: 'rgba(139,92,246,0.12)' }}>
        <Shield size={19} style={{ color: '#a78bfa' }} />
      </div>
      <div className="text-center">
        <p className="text-sm font-semibold" style={{ color: 'var(--text-primary)' }}>Audit Log</p>
        <p className="text-xs mt-1" style={{ color: 'var(--text-muted)' }}>Scores · timeline · JSON</p>
      </div>
    </button>

    {/* Error Log Button */}
    <TooltipBox text={
      !isFailed && !recoveryInfo
        ? 'No errors were logged during this pipeline run.'
        : 'Download the full error log with diagnostics and recovery details.'
    }>
      <button 
        onClick={() => (!isFailed && !recoveryInfo) ? null : handleDownloadFile('error_log.json', 'Error Log')}
        disabled={!isFailed && !recoveryInfo}
        className="w-full flex flex-col items-center gap-3 p-5 rounded-xl border transition-all hover:border-red-500/30"
        style={{
          background: 'var(--surface-3)',
          borderColor: 'var(--border)',
          opacity: !isFailed && !recoveryInfo ? 0.38 : 1,
          cursor: !isFailed && !recoveryInfo ? 'not-allowed' : 'pointer',
        }}>
        <div className="w-10 h-10 rounded-xl flex items-center justify-center" style={{ background: 'rgba(239,68,68,0.1)' }}>
          <AlertCircle size={19} style={{ color: !isFailed && !recoveryInfo ? 'var(--text-muted)' : '#f87171' }} />
        </div>
        <div className="text-center">
          <p className="text-sm font-semibold" style={{ color: !isFailed && !recoveryInfo ? 'var(--text-muted)' : 'var(--text-primary)' }}>
            Error Log
          </p>
          <p className="text-xs mt-1" style={{ color: 'var(--text-muted)' }}>
            {!isFailed && !recoveryInfo ? 'No errors recorded' : 'System diagnostics · JSON'}
          </p>
        </div>
      </button>
    </TooltipBox>
  </div>
  
  <div className="mt-4 pt-4 border-t" style={{ borderColor: 'var(--border)' }}>
    <button onClick={() => window.location.reload()}
      className="w-full flex items-center justify-center gap-2 py-3 rounded-xl text-sm font-semibold transition-all"
      style={{ background: 'var(--surface-4)', color: 'var(--text-secondary)', border: '1px solid var(--border)' }}
      onMouseEnter={e => { e.currentTarget.style.borderColor = 'var(--amber-primary)'; e.currentTarget.style.color = 'var(--amber-primary)' }}
      onMouseLeave={e => { e.currentTarget.style.borderColor = 'var(--border)'; e.currentTarget.style.color = 'var(--text-secondary)' }}>
      <RefreshCw size={14} /> Analyse Another Organisation
    </button>
    <p className="text-xs text-center mt-4 leading-relaxed px-4" style={{ color: 'var(--text-secondary)' }}>
      AI-generated output. For lead evaluation and commercial hedging purposes only.
      Human review and verification is required before any business decision.
    </p>
  </div>
</div>
      </div>
    </div>
  )
}