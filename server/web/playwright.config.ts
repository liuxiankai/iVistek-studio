import { defineConfig } from '@playwright/test'

const port = Number(process.env.IVISTEK_TEST_WEB_PORT || 15173)
if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error('Invalid test web port')
const baseURL = `http://127.0.0.1:${port}`

export default defineConfig({
  testDir: './tests',
  fullyParallel: true,
  use: {
    baseURL,
    viewport: { width: 1280, height: 900 },
    ...(process.env.IVISTEK_BROWSER ? { launchOptions: { executablePath: process.env.IVISTEK_BROWSER } } : {}),
  },
  webServer: {
    command: `pnpm dev --port ${port}`,
    url: baseURL,
    reuseExistingServer: false,
  },
})
