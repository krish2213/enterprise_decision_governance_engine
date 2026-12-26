import { useCallback, useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { faArrowRight, faPlus } from '@fortawesome/free-solid-svg-icons'

import { CheckStatus, EmptyState, ErrorNote, Icon, OutcomeLabel, PageHeader, RunStatus, Skeleton, button } from '../components/ui'
import { api, friendlyMessage } from '../lib/api'
import { useAccess, useBackend } from '../lib/backend'
import { cn } from '../lib/cn'

const when = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })

function formatDate(value) {
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? '—' : when.format(d)
}

export default function Home() {
  const { ready } = useBackend()
  const { hasCode } = useAccess()
  const [runs, setRuns] = useState(null)
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    setError('')
    try {
      const data = await api('/api/runs')
      setRuns(data.runs || [])
    } catch (e) {
      setError(friendlyMessage(e))
    }
  }, [])

  // The list depends on the code: with it, every run; without it, public samples only.
  useEffect(() => {
    if (ready) load()
  }, [ready, load, hasCode])

  return (
    <div className="flex flex-col gap-8">
      <PageHeader
        eyebrow="01 — Runs"
        title="Qualification runs"
        purpose="Every analysis EDGE has run: the outcome its fixed rules gave, whether a second model cross-checked the quotes, and what the approver decided."
        action={
          <Link
            to="/new"
            className={cn(button({ variant: 'primary' }), !hasCode && 'pointer-events-none opacity-50')}
            aria-disabled={!hasCode}
            title={hasCode ? undefined : 'Needs the access code'}
          >
            <Icon icon={faPlus} /> New analysis
          </Link>
        }
      />
      {!hasCode && (
        <p className="-mt-4 text-sm text-ink-3">
          Read-only: you can open the runs shared as public samples. Other runs, and starting an analysis, need the access code.
        </p>
      )}
      {error ? (
        <ErrorNote message={error} onRetry={load} />
      ) : runs === null ? (
        <RunsSkeleton />
      ) : runs.length === 0 ? (
        <EmptyState title={hasCode ? 'No runs yet' : 'No public samples yet'}>
          {hasCode
            ? 'Runs appear here once an analysis has started. Start one with New analysis.'
            : 'Runs are private unless shared as a public sample. Enter the access code to see every run.'}
        </EmptyState>
      ) : (
        <RunsTable runs={runs} showSharing={hasCode} />
      )}
    </div>
  )
}

function Outcome({ run }) {
  if (run.outcome) return <OutcomeLabel outcome={run.outcome} rule={run.rule} />
  if (run.rubric_label) {
    return (
      <span className="text-sm text-ink-2">
        <span className="tabular">{run.reviewed_score ?? run.initial_score ?? '—'}</span>{' '}
        <span className="text-ink-3">({run.rubric_label})</span>
      </span>
    )
  }
  return <span className="text-sm text-ink-3">No outcome</span>
}

// With the code, each run says whether visitors can see it.
function Sharing({ run }) {
  return run.public_sample ? (
    <span className="text-xs text-ink-2">Public sample</span>
  ) : (
    <span className="text-xs text-ink-3">Private</span>
  )
}

function RunsTable({ runs, showSharing }) {
  return (
    <>
      <table className="hidden w-full border-collapse text-left md:table">
        <caption className="sr-only">Qualification runs, newest first</caption>
        <thead>
          <tr className="border-b border-rule-strong">
            {['Started', 'Client', 'Outcome', 'Cross-check', 'Status', ''].map((h) => (
              <th key={h} scope="col" className="eyebrow py-3 pr-4 font-semibold">
                {h}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => (
            <tr key={r.run_id} className="group border-b border-rule hover:bg-surface">
              <td className="tabular py-3.5 pr-4 text-sm whitespace-nowrap text-ink-2">{formatDate(r.created_at)}</td>
              <td className="py-3.5 pr-4">
                <Link to={`/runs/${r.run_id}`} className="font-medium text-ink hover:text-accent">
                  {r.org_name}
                </Link>
                {r.principal_name && <div className="text-xs text-ink-3">for {r.principal_name}</div>}
                {showSharing && <Sharing run={r} />}
              </td>
              <td className="py-3.5 pr-4">
                <Outcome run={r} />
              </td>
              <td className="py-3.5 pr-4">{r.outcome ? <CheckStatus status={r.check_status} /> : <span className="text-sm text-ink-3">—</span>}</td>
              <td className="py-3.5 pr-4">
                <RunStatus status={r.status} />
              </td>
              <td className="py-3.5 text-right">
                <Link to={`/runs/${r.run_id}`} aria-label={`Open the run for ${r.org_name}`} className="text-ink-3 group-hover:text-accent">
                  <Icon icon={faArrowRight} />
                </Link>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <ul className="flex flex-col md:hidden">
        {runs.map((r) => (
          <li key={r.run_id} className="border-b border-rule">
            <Link to={`/runs/${r.run_id}`} className="flex flex-col gap-1.5 py-4">
              <span className="flex items-baseline justify-between gap-3">
                <span className="font-medium text-ink">{r.org_name}</span>
                <span className="tabular text-xs text-ink-3">{formatDate(r.created_at)}</span>
              </span>
              <Outcome run={r} />
              <span className="flex flex-wrap gap-x-4 gap-y-1">
                <RunStatus status={r.status} />
                {r.outcome && <CheckStatus status={r.check_status} />}
                {showSharing && <Sharing run={r} />}
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </>
  )
}

function RunsSkeleton() {
  return (
    <div className="flex flex-col" aria-label="Loading runs" role="status">
      {Array.from({ length: 6 }).map((_, i) => (
        <div key={i} className="flex items-center gap-6 border-b border-rule py-4">
          <Skeleton className="w-32" />
          <Skeleton className="w-48" />
          <Skeleton className="w-36" />
          <Skeleton className="hidden w-28 md:block" />
        </div>
      ))}
    </div>
  )
}
