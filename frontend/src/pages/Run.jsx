import { useCallback, useEffect, useState } from 'react'

import Loading from '../components/Loading'
import PageFailure from '../components/PageFailure'
import { useLineWhile } from '../lib/opening'
import { useApi } from '../lib/useApi'
import Result from './Result'
import Running from './Running'

// /runs/:runId — the live view while the run is queued or running, the result once it
// has finished. A refresh continues the same run from its id.

const LIVE = ['queued', 'running']

export default function Run({ runId }) {
  const { data: run, error, loading, reload } = useApi(`/api/runs/${encodeURIComponent(runId)}`)
  const [wanted, setWanted] = useState(false) // the person asked for the result
  const opening = wanted && loading
  const showResult = wanted && !loading
  useLineWhile(opening && Boolean(run))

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
  if (LIVE.includes(run.status) && !showResult) return <Running runId={runId} run={run} onFinished={openResult} />
  return (
    <div className={wanted ? 'page-in' : undefined}>
      <Result run={run} />
    </div>
  )
}
