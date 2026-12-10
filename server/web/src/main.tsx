import { Suspense } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider } from 'react-router-dom'
import App from './App'
import 'antd/dist/reset.css'
import { createNavigation } from './lib/navigation'
Object.assign(window, { g_locale: 'zh-CN' })
const router = createNavigation(<App />)
createRoot(document.getElementById('app')!).render(
  <Suspense fallback={<p role="status">正在加载…</p>}>
    <RouterProvider router={router} />
  </Suspense>,
)
