import { RotateCcwClock } from 'lucide-react'
import { Link } from 'react-router-dom'

import { dayMonth, sentence } from '../lib/format'

// Over every analysis that is not the latest finished one of its prospect and selling
// company (design: 05b). `latest` comes from the server; null on the latest itself.
export default function PastBanner({ latest }) {
  if (!latest) return null
  const when = dayMonth(latest.created_at)
  return (
    <div className="pastb" role="note">
      <RotateCcwClock size={20} />
      <p>
        <strong>You&rsquo;re viewing a past analysis.</strong> The latest{when ? `, from ${when},` : ''} {latest.outcome ? `resulted in ${sentence(latest.outcome)}.` : 'has no recorded outcome.'}
      </p>
      <Link to={`/runs/${encodeURIComponent(latest.run_id)}`}>Open the latest analysis</Link>
    </div>
  )
}
