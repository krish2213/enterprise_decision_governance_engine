import { BrowserRouter, Navigate, Route, Routes, useParams } from 'react-router-dom'

import { LoadingScreen } from './components/Loading'
import PageFailure from './components/PageFailure'
import Shell from './components/Shell'
import { BackendProvider, useBackend, useSession } from './lib/backend'
import { OpeningProvider } from './lib/opening'
import Audit from './pages/Audit'
import Decision from './pages/Decision'
import New from './pages/New'
import ErrorLogPage from './pages/ErrorLog'
import Run from './pages/Run'
import Runs from './pages/Runs'
import SignIn from './pages/SignIn'

function Home() {
  const { signedIn } = useSession()
  return <Navigate to={signedIn ? '/runs' : '/signin'} replace />
}

// A page about one analysis, keyed by id so moving between analyses starts fresh.
// `className="doc-main"`: the error log, an A4 page printed from the browser.
function RunPage({ page: Page, className }) {
  const { runId } = useParams()
  return (
    <main id="main" className={className}>
      <Page key={runId} runId={runId} />
    </main>
  )
}

// The report was a page once; it is now a file from the Finished page.
function OldReport() {
  const { runId } = useParams()
  return <Navigate to={`/runs/${encodeURIComponent(runId)}`} replace />
}

const WRONG_ADDRESS = { kind: 'not_found' }

function Pages() {
  const { ready } = useBackend()
  return (
    <OpeningProvider ready={ready}>
      {(location) => (
        <Routes location={location}>
          <Route index element={<Home />} />
          <Route
            path="signin"
            element={
              <div className="page-in">
                <SignIn />
              </div>
            }
          />
          <Route element={<Shell />}>
            <Route path="runs" element={<Runs />} />
            <Route path="new" element={<New />} />
            <Route path="runs/:runId" element={<RunPage page={Run} />} />
            <Route path="runs/:runId/decision" element={<RunPage page={Decision} />} />
            <Route path="runs/:runId/report" element={<OldReport />} />
            <Route path="runs/:runId/errors" element={<RunPage page={ErrorLogPage} className="doc-main" />} />
            <Route path="audit" element={<Audit />} />
            <Route
              path="*"
              element={
                <main id="main">
                  <PageFailure error={WRONG_ADDRESS} />
                </main>
              }
            />
          </Route>
        </Routes>
      )}
    </OpeningProvider>
  )
}

export default function App() {
  return (
    <BackendProvider>
      <LoadingScreen />
      <BrowserRouter>
        <Pages />
      </BrowserRouter>
    </BackendProvider>
  )
}
