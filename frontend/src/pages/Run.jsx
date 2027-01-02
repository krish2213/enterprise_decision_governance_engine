import { useCallback, useEffect, useState } from 'react'

import Loading from '../components/Loading'
import PageFailure from '../components/PageFailure'
import { useApi } from '../lib/useApi'
import { useWait } from '../lib/waits'
import Result from './Result'
import Running from './Running'

// /runs/:runId: the live page while the analysis runs, and for good when it failed or was
// stopped; the result once it has finished. A refresh continues the same run from its id.

const LIVE = ['queued', 'running', 'failed', 'stopped']

export default function Run({ runId }) {
  const { data: run, error, loading, reload } = useApi(`/api/runs/${encodeURIComponent(runId)}`)
  const progress = useApi(`/api/runs/${encodeURIComponent(runId)}/progress`)
  const [wanted, setWanted] = useState(false) // the person asked for the result
  const opening = wanted && loading
  const showResult = wanted && !loading
  useWait(opening, { process: 'open', run, line: false })

  // The live view stays until the result is here.
  const openResult = useCallback(() => {
    setWanted(true)
    reload()
  }, [reload])
  useEffect(() => {
    if (showResult) window.scrollTo(0, 0)
  }, [showResult])

  if (error) return <PageFailure error={error} onRetry={reload} />
  if (!run) return <Loading process="open" />
  if (LIVE.includes(run.status) && !showResult) {
    if (progress.error) return <PageFailure error={progress.error} onRetry={progress.reload} />
    if (!progress.data) return <Loading process="open" run={run} />
    return <Running runId={runId} run={run} first={progress.data} opening={opening} onFinished={openResult} />
  }
  return (
    <div className={wanted ? 'page-in' : undefined}>
      <Result run={run} />
    </div>
  )
}
