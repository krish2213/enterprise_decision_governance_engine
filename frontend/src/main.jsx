import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import App from './App'
import Phone, { onPhone } from './components/Phone'
import './index.css'

// Our fonts first, so no other font shows before them; after a second the page is drawn
// anyway. Asked for with a letter: a space would also fetch the extended Latin files.
const FONTS = ['400 16px "Schibsted Grotesk"', '500 16px "Schibsted Grotesk"', '600 16px "Schibsted Grotesk"', '700 16px "Schibsted Grotesk"', '700 16px Outfit']
const FONT_WAIT_MS = 1000

// On a phone nothing else is started, so the server is never woken.
function draw() {
  createRoot(document.getElementById('root')).render(<StrictMode>{onPhone() ? <Phone /> : <App />}</StrictMode>)
}

Promise.race([
  Promise.allSettled(FONTS.map((f) => document.fonts.load(f, 'a'))),
  new Promise((done) => setTimeout(done, FONT_WAIT_MS)),
]).then(draw)
