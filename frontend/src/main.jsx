import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import App from './App'
import Phone, { onPhone } from './components/Phone'
import './index.css'

// On a phone nothing else is started, so the server is never woken.
createRoot(document.getElementById('root')).render(<StrictMode>{onPhone() ? <Phone /> : <App />}</StrictMode>)
