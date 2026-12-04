import { defineConfig } from '@playwright/test'

const port = Number(process.env.IVISTEK_TEST_WEB_PORT || 15173)
if (!Number.isInteger(port) || port < 1024 || port > 65535) throw new Error('Invalid test web port')
const baseURL = `http://127.0.0.1:${port}`

export default defineConfig({
  testDir: './tests',
  fullyParallel: true,
  use: {
    baseURL,
    ...(process.env.IVISTEK_LIVE ? {
      storageState: process.env.IVISTEK_TEST_STORAGE_STATE,
      extraHTTPHeaders: { Origin: baseURL, 'X-Workspace': 'default' },
    } : {}),
    viewport: { width: 1280, height: 900 },
    ...(process.env.IVISTEK_BROWSER ? { launchOptions: { executablePath: process.env.IVISTEK_BROWSER } } : {}),
  },
  webServer: {
    command: `pnpm dev --port ${port}${process.env.IVISTEK_LIVE ? '' : ' --config tests/fixtures/vite.config.ts'}`,
    url: baseURL,
    reuseExistingServer: false,
  },
})
