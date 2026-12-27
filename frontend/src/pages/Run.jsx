import { useCallback, useEffect, useState } from 'react'

import Loading from '../components/Loading'
import { ErrorState } from '../components/States'
import { api } from '../lib/api'
import Result from './Result'
import Running from './Running'

// /runs/:runId — the live view while the run is queued or running, the result once it
// has finished. A refresh continues the same run from its id.

const LIVE = ['queued', 'running']

export default function Run({ runId }) {
  const [run, setRun] = useState(null)
  const [error, setError] = useState(null)
  const [showResult, setShowResult] = useState(false)

  const load = useCallback(
    async (signal) => {
      try {
        const data = await api(`/api/runs/${encodeURIComponent(runId)}`, { signal })
        setRun(data)
        setError(null)
      } catch (e) {
        if (e?.name !== 'AbortError') setError(e)
      }
    },
    [runId],
  )

  useEffect(() => {
    const ctrl = new AbortController()
    setRun(null)
    setShowResult(false)
    load(ctrl.signal)
    return () => ctrl.abort()
  }, [load])

  const openResult = useCallback(async () => {
    setRun(null)
    await load()
    setShowResult(true)
  }, [load])

  if (error && !run) {
    return (
      <div className="pad page">
        <ErrorState error={error} onRetry={() => load()} />
      </div>
    )
  }
  if (!run) return <Loading process="open" />
  if (LIVE.includes(run.status) && !showResult) {
    return <Running runId={runId} run={run} onFinished={openResult} />
  }
  return <Result run={run} />
}
