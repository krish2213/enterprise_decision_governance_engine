import { useState, useEffect, useRef } from 'react'
import {
  CheckCircle, Circle, Loader2, ChevronDown, ChevronRight,
  AlertCircle, Cpu, Wrench, Clock, XCircle, RefreshCw, Eye,
  Building2, Search, GitMerge, BarChart2, ShieldCheck, FileBarChart2,
} from 'lucide-react'

// ── IST helpers ────────────────────────────────────────────────────────────────
const toIST = (dateStr) => {
  if (!dateStr) return '--:--:--'
  const d = new Date(dateStr)
  if (isNaN(d.getTime())) return '--:--:--'
  return d.toLocaleTimeString('en-IN', {
    timeZone: 'Asia/Kolkata',
    hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
  })
}
const nowIST = () => new Date().toLocaleTimeString('en-IN', {
  timeZone: 'Asia/Kolkata',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
})

// ── Stage config ───────────────────────────────────────────────────────────────
// Keys MUST match exactly what _log_stage() writes in main.py.
// main.py uses "— Started" (not "— In Progress") — all keys reflect that.
const STAGE_LABELS = {
  'initializing':                          'Initializing',
  'Pipeline Initialisation':               'Pipeline Initialisation',
  'Company Context Extraction — Started':  'Company Context Extraction',
  'Company Context Extraction — Complete': 'Company Context Extraction — Done',
  'Client Data Collection — Started':      'Client Data Collection',
  'Client Data Collection — Complete':     'Client Data Collection — Done',
  'Client Context Synthesis — Started':    'Client Context Synthesis',
  'Client Context Synthesis — Complete':   'Client Context Synthesis — Done',
  'Compatibility Scoring — Started':       'Compatibility Scoring',
  'Compatibility Scoring — Complete':      'Compatibility Scoring — Done',
  'Governance Audit — Started':            'Governance Audit',
  'Governance Audit — Complete':           'Governance Audit — Done',
  'Report Generation — Started':           'Report Generation',
  'Report Generation — Complete':          'Report Generation — Done',
  'CRM Lead Push — Started':               'CRM Lead Push',
  'Pipeline — Complete':                   'Pipeline Complete',
  'failed':                                'Pipeline Failed',
}

const STAGE_PROGRESS = {
  'initializing':                          2,
  'Pipeline Initialisation':               4,
  'Company Context Extraction — Started':  10,
  'Company Context Extraction — Complete': 18,
  'Client Data Collection — Started':      22,
  'Client Data Collection — Complete':     33,
  'Client Context Synthesis — Started':    36,
  'Client Context Synthesis — Complete':   48,
  'Compatibility Scoring — Started':       52,
  'Compatibility Scoring — Complete':      60,
  'Governance Audit — Started':            63,
  'Governance Audit — Complete':           74,
  'Report Generation — Started':           78,
  'Report Generation — Complete':          90,
  'CRM Lead Push — Started':               95,
  'Pipeline — Complete':                  100,
  'failed':                               100,
}

// ── Agent icon map ─────────────────────────────────────────────────────────────
// Each agent gets a distinct Lucide icon — larger, professional, no emojis.
// Rendered as a component inside a styled container in AgentCard.
const AGENT_ICONS = {
  company_analyst:    Building2,
  client_collector:   Search,
  client_synthesizer: GitMerge,
  scorer:             BarChart2,
  auditor:            ShieldCheck,
  reporter:           FileBarChart2,
}

// Color tint per agent — gives each card a distinct identity in the feed
const AGENT_ICON_COLORS = {
  company_analyst:    '#60a5fa',  // blue-400
  client_collector:   '#34d399',  // emerald-400
  client_synthesizer: '#a78bfa',  // violet-400
  scorer:             '#fbbf24',  // amber-400
  auditor:            '#f87171',  // red-400
  reporter:           '#6ee7b7',  // teal-300
}

// ── Agent definitions ──────────────────────────────────────────────────────────
const AGENT_SEQUENCE = [
  {
    id: 'company_analyst',
    name: 'Principal Company Analyst',
    tool: 'retrieve_principal_company_context',
    description: 'Extracting principal company intelligence from internal knowledge base',
  },
  {
    id: 'client_collector',
    name: 'Client Data Collector',
    tool: 'fetch_target_client_info + fetch_target_client_latest_news',
    description: 'Acquiring client profile via web intelligence and signal channels',
  },
  {
    id: 'client_synthesizer',
    name: 'Client Context Synthesizer',
    tool: 'retrieve_target_client_internal_docs',
    description: 'Synthesising all client signals into structured intelligence context',
  },
  {
    id: 'scorer',
    name: 'Lead Scoring Model',
    tool: 'calculate_relevance_score',
    description: 'Evaluating lead compatibility across 6 weighted dimensions',
  },
  {
    id: 'auditor',
    name: 'Senior Compatibility Auditor',
    tool: 'CompatibilityDebateEngine',
    description: 'Multi-agent governance debate to validate and refine the compatibility score',
  },
  {
    id: 'reporter',
    name: 'Final Report Presenter',
    tool: 'Report synthesis',
    description: 'Generating the final B2B compatibility intelligence report',
  },
]

const AGENT_ID_TO_INDEX = {
  company_analyst:    0,
  client_collector:   1,
  client_synthesizer: 2,
  scorer:             3,
  auditor:            4,
  reporter:           5,
}

const AGENT_PROGRESS = {
  company_analyst:    10,
  client_collector:   25,
  client_synthesizer: 40,
  scorer:             55,
  auditor:            70,
  reporter:           85,
}

// ── Step entry renderer ────────────────────────────────────────────────────────
// Color system on dark surface:
//   tool_start → slate-400 (#94a3b8)  cool neutral initiation
//   tool_end   → teal-300  (#5eead4)  soft completion
//   llm        → dim muted at 50%     quiet background heartbeat
//   milestone  → green-400 (#4ade80)  clear success
function StepLine({ entry }) {
  const time = useRef(toIST(entry.timestamp))
  const { kind, detail } = entry
  const colorMap = {
    tool_start: '#94a3b8',
    tool_end:   '#5eead4',
    llm:        '#525252',
    milestone:  '#4ade80',
  }
  const color = colorMap[kind] || 'var(--text-secondary)'
  return (
    <p className="text-xs mb-0.5 last:mb-0 log-line leading-relaxed"
      style={{ color, opacity: kind === 'llm' ? 0.55 : 1 }}>
      <span className="font-mono text-xs" style={{ color: '#404040', opacity: 0.9 }}>
        [{time.current}]{' '}
      </span>
      {detail}
    </p>
  )
}

// ── Timeline item ──────────────────────────────────────────────────────────────
function TimelineItem({ stage, timestamp, isActive, isDone, isLast }) {
  return (
    <div className="flex gap-3 animate-slide-right">
      <div className="flex flex-col items-center">
        <div className={`w-7 h-7 rounded-full flex items-center justify-center shrink-0 transition-all duration-500 ${
          isDone  ? 'border border-green-500 bg-green-500/15' :
          isActive ? 'border-2 border-amber-400 animate-pulse-ring' :
                    'border border-[var(--border)]'
        }`} style={{ background: isActive ? 'var(--amber-glow)' : undefined }}>
          {isDone  ? <CheckCircle size={13} color="#22c55e" /> :
           isActive ? <Loader2 size={13} color="var(--amber-primary)" className="animate-spin" /> :
                      <Circle size={13} color="var(--text-muted)" />}
        </div>
        {!isLast && (
          <div className="w-px flex-1 mt-1"
            style={{ background: isDone ? 'rgba(34,197,94,0.4)' : 'var(--border)', minHeight: 16 }} />
        )}
      </div>
      <div className="pb-5 flex-1 min-w-0">
        <p className="text-xs font-semibold leading-tight"
          style={{ color: isDone ? '#22c55e' : isActive ? 'var(--amber-primary)' : 'var(--text-muted)' }}>
          {stage}
        </p>
        {timestamp && (
          <p className="text-xs mt-0.5 flex items-center gap-1" style={{ color: 'var(--text-muted)' }}>
            <Clock size={9} />{toIST(timestamp)}
          </p>
        )}
      </div>
    </div>
  )
}

// ── Agent card ─────────────────────────────────────────────────────────────────
function AgentCard({ agent, isActive, isDone, isFailed, realSteps }) {
  const [expanded, setExpanded] = useState(false)
  const logEndRef = useRef(null)

  useEffect(() => { if (isActive) setExpanded(true) }, [isActive])

  useEffect(() => {
    if (isActive && logEndRef.current) {
      logEndRef.current.scrollIntoView({ behavior: 'smooth' })
    }
  }, [realSteps.length, isActive])

  // Deduplicate consecutive llm heartbeats — keep only the latest
  const displaySteps = realSteps.reduce((acc, entry) => {
    if (entry.kind === 'llm' && acc.length > 0 && acc[acc.length - 1].kind === 'llm') {
      acc[acc.length - 1] = entry
    } else {
      acc.push(entry)
    }
    return acc
  }, [])

  // Current tool in header: skip reasoning/llm entries — show real MCP tool only
  const latestTool = [...realSteps].reverse().find(
    s => s.kind === 'tool_start' && s.tool !== 'reasoning' && s.tool !== 'llm'
  )
  const currentTool = latestTool ? latestTool.tool : agent.tool

  const AgentIcon = AGENT_ICONS[agent.id] || Cpu
  const iconColor = AGENT_ICON_COLORS[agent.id] || 'var(--amber-primary)'

  if (isActive) {
    return (
      <div className="rounded-xl overflow-hidden transition-all duration-300 amber-glow"
        style={{ background: 'var(--surface-2)', border: '1px solid var(--border-strong)' }}>
        <div className="flex items-center gap-3 px-4 py-3">
          {/* Professional icon container — larger, colored, distinct per agent */}
          <div className="w-9 h-9 rounded-lg flex items-center justify-center shrink-0"
            style={{ background: `${iconColor}18`, border: `1px solid ${iconColor}40` }}>
            <AgentIcon size={17} style={{ color: iconColor }} />
          </div>
          <div className="flex-1 min-w-0">
            <div className="flex items-center gap-2 flex-wrap">
              <p className="text-sm font-semibold" style={{ color: 'var(--amber-primary)' }}>
                {agent.name}
              </p>
              <span className="inline-flex items-center gap-1 text-xs px-2 py-0.5 rounded-full animate-blink shrink-0"
                style={{ background: 'var(--amber-glow)', color: 'var(--amber-primary)', border: '1px solid var(--amber-primary)' }}>
                <span style={{ width: 5, height: 5, borderRadius: '50%', background: 'var(--amber-primary)', display: 'inline-block' }} />
                LIVE
              </span>
            </div>
            <div className="flex items-center gap-1 mt-0.5">
              <Wrench size={10} style={{ color: 'var(--amber-primary)', opacity: 0.7 }} />
              <span className="text-xs truncate" style={{ color: 'var(--amber-primary)', opacity: 0.85 }}>
                {currentTool}
              </span>
            </div>
          </div>
        </div>
        <div className="px-4 pb-4">
          <div className="rounded-lg p-3 max-h-44 overflow-y-auto"
            style={{ background: 'var(--surface-3)', border: '1px solid var(--border)' }}>
            {displaySteps.length > 0 ? (
              <>
                {displaySteps.map((s, i) => <StepLine key={i} entry={s} />)}
                <div ref={logEndRef} />
              </>
            ) : (
              <p className="text-xs font-mono" style={{ color: 'var(--text-muted)' }}>
                {agent.description}
              </p>
            )}
          </div>
        </div>
      </div>
    )
  }

  if (isDone) {
    return (
      <div className="rounded-xl overflow-hidden transition-all duration-300"
        style={{ background: 'var(--surface-2)', border: '1px solid rgba(34,197,94,0.25)' }}>
        <div className="flex items-center gap-3 px-4 py-2.5 cursor-pointer select-none"
          onClick={() => setExpanded(e => !e)}>
          <div className="w-8 h-8 rounded-lg flex items-center justify-center shrink-0"
            style={{ background: 'rgba(34,197,94,0.08)', border: '1px solid rgba(34,197,94,0.2)' }}>
            <AgentIcon size={15} style={{ color: '#22c55e' }} />
          </div>
          <div className="flex-1 min-w-0 flex items-center gap-2">
            <CheckCircle size={12} color="#22c55e" className="shrink-0" />
            <p className="text-sm font-semibold truncate" style={{ color: '#22c55e' }}>{agent.name}</p>
          </div>
          <div className="shrink-0" style={{ color: 'var(--text-muted)' }}>
            {expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          </div>
        </div>
        {expanded && displaySteps.length > 0 && (
          <div className="px-4 pb-3">
            <div className="rounded-lg p-3 max-h-28 overflow-y-auto"
              style={{ background: 'var(--surface-3)', border: '1px solid var(--border)' }}>
              {displaySteps.map((s, i) => <StepLine key={i} entry={s} />)}
            </div>
          </div>
        )}
      </div>
    )
  }

  if (isFailed) {
    return (
      <div className="rounded-xl overflow-hidden"
        style={{ background: 'var(--surface-2)', border: '1px solid rgba(239,68,68,0.3)' }}>
        <div className="flex items-center gap-3 px-4 py-2.5">
          <div className="w-8 h-8 rounded-lg flex items-center justify-center shrink-0"
            style={{ background: 'rgba(239,68,68,0.08)' }}>
            <AgentIcon size={15} style={{ color: '#f87171' }} />
          </div>
          <XCircle size={13} color="#f87171" className="shrink-0" />
          <p className="text-sm font-semibold text-red-400 truncate">{agent.name}</p>
        </div>
      </div>
    )
  }

  // Waiting
  return (
    <div className="rounded-xl overflow-hidden opacity-35"
      style={{ background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
      <div className="flex items-center gap-3 px-4 py-2.5">
        <div className="w-8 h-8 rounded-lg flex items-center justify-center shrink-0"
          style={{ background: 'var(--surface-3)' }}>
          <AgentIcon size={15} style={{ color: 'var(--text-muted)' }} />
        </div>
        <p className="text-xs truncate" style={{ color: 'var(--text-muted)' }}>{agent.name}</p>
        <Circle size={11} color="var(--text-muted)" className="shrink-0 ml-auto" />
      </div>
    </div>
  )
}

// ── Failed screen ──────────────────────────────────────────────────────────────
function FailedScreen({ orgName, failureMessage, errors, onViewPartial, onRestart }) {
  return (
    <div className="min-h-screen flex items-center justify-center px-8" style={{ background: 'var(--surface)' }}>
      <div className="w-full max-w-lg text-center animate-float-in">
        <div className="w-16 h-16 rounded-2xl flex items-center justify-center mx-auto mb-6"
          style={{ background: 'rgba(239,68,68,0.12)', border: '1px solid rgba(239,68,68,0.35)' }}>
          <XCircle size={32} color="#ef4444" />
        </div>
        <h2 className="text-3xl font-bold mb-2" style={{ color: 'var(--text-primary)' }}>Pipeline Terminated</h2>
        <p className="text-sm mb-1 px-4 font-mono" style={{ color: 'var(--text-muted)' }}>org: {orgName}</p>
        <div className="rounded-xl p-4 my-6 text-left"
          style={{ background: 'rgba(239,68,68,0.08)', border: '1px solid rgba(239,68,68,0.25)' }}>
          <p className="text-xs text-red-300 leading-relaxed break-words">
            {failureMessage || 'An unexpected error terminated the pipeline.'}
          </p>
          {errors?.length > 0 && (
            <div className="mt-3 pt-3 border-t border-red-500/20">
              <p className="text-xs text-red-400/70 mb-1">Recent errors:</p>
              {errors.slice(-3).map((e, i) => (
                <p key={i} className="text-xs font-mono text-red-300/70 truncate">
                  [{e.stage}] {e.error_message}
                </p>
              ))}
            </div>
          )}
        </div>
        <p className="text-xs mb-8" style={{ color: 'var(--text-muted)' }}>
          Saved locally as{' '}
          <span className="font-mono" style={{ color: 'var(--amber-primary)' }}>
            partial_report_{orgName}.json
          </span>{' '}
          and{' '}
          <span className="font-mono" style={{ color: 'var(--amber-primary)' }}>error_log.json</span>
        </p>
        <div className="flex gap-3 justify-center">
          <button onClick={onViewPartial}
            className="flex items-center gap-2 px-5 py-3 rounded-xl text-sm font-semibold"
            style={{ background: 'var(--surface-3)', color: 'var(--text-secondary)', border: '1px solid var(--border)' }}>
            <Eye size={15} /> View Partial Results
          </button>
          <button onClick={onRestart}
            className="flex items-center gap-2 px-5 py-3 rounded-xl text-sm font-semibold btn-shimmer"
            style={{ background: 'linear-gradient(135deg, var(--amber-primary), var(--amber-deep))', color: 'var(--surface)' }}>
            <RefreshCw size={15} /> Start New Analysis
          </button>
        </div>
      </div>
    </div>
  )
}

// ── Main dashboard ─────────────────────────────────────────────────────────────
export default function ExecutionDashboard({ orgName, onComplete, addToast }) {
  const [status, setStatus]                 = useState(null)
  const [activeAgentIdx, setActiveAgentIdx] = useState(-1)
  const [doneAgents, setDoneAgents]         = useState(new Set())
  const [elapsedSeconds, setElapsedSeconds] = useState(0)
  const [hardFailed, setHardFailed]         = useState(false)
  const [failureMessage, setFailureMessage] = useState('')
  const [failureErrors, setFailureErrors]   = useState([])
  const [progressPct, setProgressPct]       = useState(4)
  const [pollError, setPollError]           = useState(0)
  const [completionCountdown, setCompletionCountdown] = useState(null)
  const [stepsByAgent, setStepsByAgent]     = useState({})

  const pollRef          = useRef(null)
  const timerRef         = useRef(null)
  const countdownRef     = useRef(null)
  const startTimeRef     = useRef(Date.now())
  const completedRef     = useRef(false)
  const currentAgentRef  = useRef(-1)
  const pendingOutputRef = useRef(null)
  // Tracks how many extra polls to run after is_complete before starting countdown
  const completionHoldRef = useRef(0)

  const startCompletionCountdown = (pipelineOutput) => {
    pendingOutputRef.current = pipelineOutput
    let secs = 10
    setCompletionCountdown(secs)
    countdownRef.current = setInterval(() => {
      secs -= 1
      setCompletionCountdown(secs)
      if (secs <= 0) {
        clearInterval(countdownRef.current)
        onComplete(pendingOutputRef.current, false)
      }
    }, 1000)
  }

  useEffect(() => {
    timerRef.current = setInterval(() => {
      setElapsedSeconds(Math.floor((Date.now() - startTimeRef.current) / 1000))
    }, 1000)

    const poll = async () => {
      try {
        const res = await fetch(`/api/status/${encodeURIComponent(orgName)}`)
        if (!res.ok) throw new Error(`HTTP ${res.status}`)
        const data = await res.json()
        setPollError(0)
        setStatus(data)

        // ── Agent tracking ────────────────────────────────────────────────────
        const currentAgentId = data.current_agent
        if (currentAgentId && AGENT_ID_TO_INDEX[currentAgentId] !== undefined) {
          const agentIdx = AGENT_ID_TO_INDEX[currentAgentId]
          const pct = AGENT_PROGRESS[currentAgentId] ?? 4
          setProgressPct(pct)
          if (agentIdx !== currentAgentRef.current) {
            setDoneAgents(prev => {
              const next = new Set(prev)
              for (let i = 0; i < agentIdx; i++) next.add(i)
              return next
            })
            setActiveAgentIdx(agentIdx)
            currentAgentRef.current = agentIdx
          }
        }

        // Stage-driven progress (covers CRM push and Pipeline Complete)
        if (data.current_stage && STAGE_PROGRESS[data.current_stage]) {
          const stagePct = STAGE_PROGRESS[data.current_stage]
          setProgressPct(prev => Math.max(prev, stagePct))
        }

        // Steps feed
        if (data.steps && Array.isArray(data.steps)) {
          const grouped = {}
          for (const entry of data.steps) {
            if (!grouped[entry.agent]) grouped[entry.agent] = []
            grouped[entry.agent].push(entry)
          }
          setStepsByAgent(grouped)
        }

        if (!completedRef.current) {
          if (data.is_complete) {
            // ── Pipeline Complete visibility fix ──────────────────────────────
            // When is_complete first fires, mark everything done visually
            // (progress 100%, all agents green) immediately so the user sees
            // "Pipeline — Complete" in green in the timeline. After 2 more
            // polls (~3s) start the countdown to give the user time to see it.
            if (completionHoldRef.current === 0) {
              // First detection — apply terminal visual state immediately
              setDoneAgents(new Set([0, 1, 2, 3, 4, 5]))
              setProgressPct(100)
              setActiveAgentIdx(-1)
            }
            completionHoldRef.current += 1
            if (completionHoldRef.current >= 2) {
              // After 2 polls (~3s) — user has seen the green complete state
              completedRef.current = true
              clearInterval(pollRef.current)
              clearInterval(timerRef.current)
              addToast('success', `"${orgName}" analysis complete! Redirecting in 10s...`)
              startCompletionCountdown(data.pipeline_output)
            }

          } else if (data.is_failed) {
            completedRef.current = true
            clearInterval(pollRef.current)
            clearInterval(timerRef.current)
            setHardFailed(true)
            setFailureMessage(data.error_message || 'Pipeline encountered an error.')
            setFailureErrors(data.errors || [])
            addToast('error', data.error_message || 'Pipeline failed. Check error log.')
          }
        }
      } catch {
        setPollError(prev => {
          const next = prev + 1
          if (next >= 5 && !completedRef.current) {
            addToast('warning', 'Lost connection to Flask API. Retrying...')
          }
          return next
        })
      }
    }

    poll()
    pollRef.current = setInterval(poll, 1500)

    return () => {
      clearInterval(pollRef.current)
      clearInterval(timerRef.current)
      clearInterval(countdownRef.current)
    }
  }, [orgName])

  const mins = Math.floor(elapsedSeconds / 60)
  const secs = elapsedSeconds % 60
  const timeline = status?.timeline || []
  const isFailed = hardFailed || status?.current_stage === 'failed'

  const progressLabel = progressPct === 100
    ? 'Pipeline Complete'
    : (STAGE_LABELS[status?.current_stage] || 'Pipeline Starting...')

  if (hardFailed) {
    return (
      <FailedScreen
        orgName={orgName}
        failureMessage={failureMessage}
        errors={failureErrors}
        onViewPartial={() => onComplete(status?.partial_output || null, true)}
        onRestart={() => window.location.reload()}
      />
    )
  }

  return (
    <div className="min-h-screen flex flex-col" style={{ background: 'var(--surface)' }}>

      {/* Header */}
      <header className="px-8 py-4 flex items-center justify-between border-b shrink-0"
        style={{ borderColor: 'var(--border)' }}>
        <div className="flex items-center gap-3">
          <div className="w-8 h-8 rounded-lg flex items-center justify-center btn-shimmer"
            style={{ background: 'var(--amber-primary)' }}>
            <span className="text-black font-bold text-sm">EDGE</span>
          </div>
          <h1 className="text-xl font-semibold gradient-text">B2B Compatibility Engine</h1>
        </div>
        <div className="flex items-center gap-4">
          {pollError >= 3 && (
            <div className="flex items-center gap-1.5 px-2 py-1 rounded-lg"
              style={{ background: 'rgba(239,68,68,0.1)', border: '1px solid rgba(239,68,68,0.3)' }}>
              <AlertCircle size={12} color="#ef4444" />
              <span className="text-xs text-red-400">API unreachable</span>
            </div>
          )}
          {completionCountdown !== null && (
            <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg text-xs font-semibold"
              style={{ background: 'rgba(34,197,94,0.1)', border: '1px solid rgba(34,197,94,0.3)', color: '#22c55e' }}>
              <CheckCircle size={13} />
              Viewing results in {completionCountdown}s
              <button
                onClick={() => { clearInterval(countdownRef.current); onComplete(pendingOutputRef.current, false) }}
                className="ml-1 underline text-xs" style={{ color: '#22c55e' }}>
                Now
              </button>
            </div>
          )}
          <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg"
            style={{ background: 'var(--surface-3)', border: '1px solid var(--border)' }}>
            <Cpu size={13} style={{ color: 'var(--amber-primary)' }} />
            <span className="text-sm" style={{ color: 'var(--text-secondary)' }}>{orgName}</span>
          </div>
          <div className="text-sm tabular-nums font-mono" style={{ color: 'var(--text-muted)' }}>
            {String(mins).padStart(2, '0')}:{String(secs).padStart(2, '0')}
          </div>
        </div>
      </header>

      {/* Progress bar */}
      <div className="px-8 py-3 flex items-center gap-3 border-b shrink-0"
        style={{ borderColor: 'var(--border)', background: 'var(--surface-2)' }}>
        <div className="flex items-center gap-2 shrink-0">
          {isFailed
            ? <XCircle size={14} color="#ef4444" />
            : progressPct === 100
              ? <CheckCircle size={14} color="#22c55e" />
              : <Loader2 size={14} className="animate-spin" style={{ color: 'var(--amber-primary)' }} />}
          <span className="text-xs"
            style={{ color: isFailed ? '#f87171' : progressPct === 100 ? '#22c55e' : 'var(--amber-primary)' }}>
            {progressLabel}
          </span>
        </div>
        <div className="flex-1 h-1.5 rounded-full overflow-hidden ml-2"
          style={{ background: 'var(--surface-3)' }}>
          <div className="h-full rounded-full transition-all duration-700"
            style={{
              width: `${progressPct}%`,
              background: isFailed
                ? 'linear-gradient(90deg, #ef4444, #dc2626)'
                : progressPct === 100
                  ? 'linear-gradient(90deg, #22c55e, #16a34a)'
                  : 'linear-gradient(90deg, var(--amber-primary), var(--amber-deep))',
            }}>
            {progressPct < 100 && !isFailed && (
              <div className="h-full w-full rounded-full progress-animated opacity-30" />
            )}
          </div>
        </div>
        <span className="text-xs shrink-0 font-mono" style={{ color: 'var(--text-muted)' }}>
          {progressPct}%
        </span>
      </div>

      {/* Split layout */}
      <div className="flex-1 flex overflow-hidden">

        {/* LEFT — Pipeline Timeline */}
        <div className="w-72 shrink-0 border-r flex flex-col overflow-hidden"
          style={{ borderColor: 'var(--border)', background: 'var(--surface-2)' }}>
          <div className="px-5 pt-5 pb-2 shrink-0">
            <div className="flex items-center gap-2">
              <div className="w-1.5 h-4 rounded-full" style={{ background: 'var(--amber-primary)' }} />
              <h3 className="text-xs uppercase tracking-widest" style={{ color: 'var(--text-muted)' }}>
                Pipeline Timeline
              </h3>
            </div>
          </div>

          <div className="flex-1 overflow-y-auto px-5 pb-4">
            {status?.started_at && (
              <div className="flex items-center gap-1.5 pt-3 pb-2">
                <Clock size={10} style={{ color: 'var(--text-muted)' }} />
                <p className="text-xs font-mono" style={{ color: 'var(--text-muted)' }}>
                  Started {toIST(status.started_at)} IST
                </p>
              </div>
            )}
            {timeline.length > 0 ? (
              <div className="flex flex-col pt-1">
                {timeline.map((item, i) => (
                  <TimelineItem
                    key={i}
                    stage={item.stage}
                    timestamp={item.timestamp}
                    isDone={i < timeline.length - 1}
                    isActive={i === timeline.length - 1 && progressPct < 100}
                    isLast={i === timeline.length - 1}
                  />
                ))}
              </div>
            ) : (
              <div className="flex gap-3 pt-2">
                <div className="w-7 h-7 rounded-full flex items-center justify-center border-2 animate-pulse-ring shrink-0"
                  style={{ borderColor: 'var(--amber-primary)', background: 'var(--amber-glow)' }}>
                  <Loader2 size={12} color="var(--amber-primary)" className="animate-spin" />
                </div>
                <div>
                  <p className="text-xs font-semibold" style={{ color: 'var(--amber-primary)' }}>
                    Pipeline Starting
                  </p>
                  <p className="text-xs mt-0.5 font-mono" style={{ color: 'var(--text-muted)' }}>
                    {nowIST()}
                  </p>
                </div>
              </div>
            )}
          </div>
        </div>

        {/* RIGHT — Agent Activity Feed */}
        <div className="flex-1 flex flex-col overflow-hidden">
          <div className="px-6 pt-5 pb-2 shrink-0">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <div className="w-1.5 h-4 rounded-full" style={{ background: 'var(--amber-primary)' }} />
                <h3 className="text-xs uppercase tracking-widest" style={{ color: 'var(--text-muted)' }}>
                  Agent Activity Feed
                </h3>
              </div>
              {activeAgentIdx >= 0 && progressPct < 100 && !isFailed && (
                <div className="flex items-center gap-1.5 px-2 py-1 rounded-full text-xs"
                  style={{ background: 'var(--amber-glow)', border: '1px solid var(--border)', color: 'var(--amber-primary)' }}>
                  <span style={{ width: 6, height: 6, borderRadius: '50%', background: 'var(--amber-primary)', display: 'inline-block', animation: 'pulse-ring 1.5s infinite' }} />
                  Live
                </div>
              )}
            </div>
          </div>

          <div className="flex-1 overflow-y-auto px-6 pb-6 pt-2">
            <div className="flex flex-col gap-2">
              {AGENT_SEQUENCE.map((agent, idx) => (
                <AgentCard
                  key={agent.id}
                  agent={agent}
                  isActive={activeAgentIdx === idx && progressPct < 100 && !completedRef.current}
                  isDone={doneAgents.has(idx) || progressPct === 100}
                  isFailed={isFailed && activeAgentIdx === idx}
                  realSteps={stepsByAgent[agent.id] || []}
                />
              ))}
            </div>

            {status?.errors?.length > 0 && (
              <div className="mt-4 rounded-xl p-4 animate-float-in"
                style={{ background: 'rgba(239,68,68,0.07)', border: '1px solid rgba(239,68,68,0.25)' }}>
                <div className="flex items-center gap-2 mb-2">
                  <AlertCircle size={14} color="#ef4444" />
                  <span className="text-sm font-semibold text-red-400">Logged Errors</span>
                  <span className="text-xs px-1.5 py-0.5 rounded font-mono"
                    style={{ background: 'rgba(239,68,68,0.2)', color: '#f87171' }}>
                    {status.errors.length}
                  </span>
                </div>
                {status.errors.slice(-3).map((err, i) => (
                  <p key={i} className="text-xs font-mono text-red-300/80 mb-1 last:mb-0 leading-relaxed">
                    [{err.stage}] {err.error_message}
                  </p>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}