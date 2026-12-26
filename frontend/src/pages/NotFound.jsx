import { Link } from 'react-router-dom'

import { PageHeader, button } from '../components/ui'

export default function NotFound() {
  return (
    <div className="flex flex-col gap-6">
      <PageHeader eyebrow="Not found" title="This page does not exist" purpose="The link may be mistyped, or the run may have been removed under the retention rules." />
      <div>
        <Link to="/" className={button({ variant: 'secondary' })}>
          Back to runs
        </Link>
      </div>
    </div>
  )
}
