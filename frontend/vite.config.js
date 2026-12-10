import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// In development the Vue app runs on :5173 and forwards API and WebSocket calls to Django on :8000.
export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://localhost:8000',
      '/ws': { target: 'ws://localhost:8000', ws: true },
    },
  },
})
