import { defineConfig } from 'vite'
import { Agent as HttpAgent } from 'node:http'
import { Agent as HttpsAgent } from 'node:https'

const apiTarget = process.env.IVISTEK_API_URL || 'http://127.0.0.1:8100'
const ApiAgent = apiTarget.startsWith('https:') ? HttpsAgent : HttpAgent

export default defineConfig({
  optimizeDeps: {
    entries: ['src/main.tsx', 'src/features/**/*.tsx'],
    // antd 与 pro-components 预构建成单个 chunk：否则 dev 模式下每个子模块单独请求，
    // 首次进入路由时模块数过多，并行跑 E2E 容易超过断言超时而停在 Suspense fallback。
    include: [
      'react',
      'react-dom/client',
      '@antv/x6',
      'react-router-dom',
      'mobx-react-lite',
      'antd',
      '@ant-design/pro-components',
      'lucide-react',
    ],
  },
  esbuild: { jsx: 'automatic' },

  server: {
    port: 5173,
    strictPort: true,
    proxy: {
      '/api': {
        target: apiTarget,
        agent: new ApiAgent({ keepAlive: true, maxFreeSockets: 8 }),
        // Preserve the browser-facing Host so backend same-origin checks match Origin.
        changeOrigin: false,
      },
    },
  },
})
