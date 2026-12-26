import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter, Route, Routes } from 'react-router-dom'

import AppShell from './components/AppShell'
import './index.css'
import { BackendProvider } from './lib/backend'
import Home from './pages/Home'
import NotFound from './pages/NotFound'
import Pending from './pages/Pending'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <BackendProvider>
      <BrowserRouter>
        <Routes>
          <Route element={<AppShell />}>
            <Route index element={<Home />} />
            <Route path="new" element={<Pending title="New analysis" />} />
            <Route path="runs/:runId" element={<Pending title="Run" />} />
            <Route path="audit" element={<Pending title="Audit log" />} />
            <Route path="*" element={<NotFound />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </BackendProvider>
  </StrictMode>,
)
