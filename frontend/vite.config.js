import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// API calls go to the relative /api path: the Vite proxy in development, a Vercel
// rewrite in production (same origin, so no CORS and no cookies across sites).
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': { target: 'http://localhost:5000', changeOrigin: true },
    },
  },
})
