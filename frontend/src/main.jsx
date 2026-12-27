import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'

import Shell from './components/Shell'
import './index.css'
import { BackendProvider, useSession } from './lib/backend'
import Building from './pages/Building'
import NotFound from './pages/NotFound'
import SignIn from './pages/SignIn'

function Home() {
  const { signedIn } = useSession()
  return <Navigate to={signedIn ? '/runs' : '/signin'} replace />
}

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BackendProvider>
      <BrowserRouter>
        <Routes>
          <Route index element={<Home />} />
          <Route path="signin" element={<SignIn />} />
          <Route element={<Shell />}>
            <Route path="runs" element={<Building title="Runs" />} />
            <Route path="new" element={<Building title="New analysis" />} />
            <Route path="runs/:runId/*" element={<Building title="Run" />} />
            <Route path="audit" element={<Building title="Audit log" />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </BackendProvider>
  </StrictMode>,
)
