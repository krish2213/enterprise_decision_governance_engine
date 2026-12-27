import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes, useParams } from 'react-router-dom'

import Shell from './components/Shell'
import './index.css'
import { BackendProvider, useSession } from './lib/backend'
import Building from './pages/Building'
import New from './pages/New'
import NotFound from './pages/NotFound'
import Run from './pages/Run'
import Runs from './pages/Runs'
import SignIn from './pages/SignIn'

function Home() {
  const { signedIn } = useSession()
  return <Navigate to={signedIn ? '/runs' : '/signin'} replace />
}

// Keyed by id so moving between runs starts fresh.
function RunRoute() {
  const { runId } = useParams()
  return <Run key={runId} runId={runId} />
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BackendProvider>
      <BrowserRouter>
        <Routes>
          <Route index element={<Home />} />
          <Route path="signin" element={<SignIn />} />
          <Route element={<Shell />}>
            <Route path="runs" element={<Runs />} />
            <Route path="new" element={<New />} />
            <Route path="runs/:runId" element={<RunRoute />} />
            <Route path="runs/:runId/*" element={<Building title="Run" />} />
            <Route path="audit" element={<Building title="Audit log" />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </BackendProvider>
  </StrictMode>,
)
