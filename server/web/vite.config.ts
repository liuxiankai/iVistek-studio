import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: process.env.IVISTEK_API_URL || 'http://127.0.0.1:8100',
        // Preserve the browser-facing Host so backend same-origin checks match Origin.
        changeOrigin: false,
      },
    },
  },
})
