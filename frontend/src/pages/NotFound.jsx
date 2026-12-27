import { Link } from 'react-router-dom'

import { StateBlock } from '../components/States'

export default function NotFound() {
  return (
    <main id="main" className="pad state-page">
      <StateBlock
        mark="alert"
        title="This page does not exist"
        text="The link may be mistyped, or the run may have been removed under the retention rules."
        action={
          <Link to="/runs" className="btn btn-sm">
            Back to runs
          </Link>
        }
      />
    </main>
  )
}
