import { test, expect } from '@playwright/test'
import { createServer as createHttpServer } from 'node:http'
import type { AddressInfo } from 'node:net'
import { createServer as createViteServer, type ProxyOptions } from 'vite'
import config from '../vite.config'

test('development proxy preserves browser origin and host for protected API operations', async ({ request }) => {
  const backend = createHttpServer((req, res) => {
    const sameOrigin = req.headers.origin === `http://${req.headers.host}`
    res.writeHead(sameOrigin ? 200 : 403, { 'Content-Type': 'application/json' })
    res.end(JSON.stringify({ host: req.headers.host, origin: req.headers.origin }))
  })
  await new Promise<void>(resolve => backend.listen(0, '127.0.0.1', resolve))
  const proxy = config.server!.proxy!['/api'] as ProxyOptions
  const frontend = await createViteServer({
    ...config,
    configFile: false,
    optimizeDeps: { noDiscovery: true, include: [] },
    cacheDir: 'var/test-dev-proxy-cache',
    server: {
      ...config.server,
      host: '127.0.0.1',
      port: 15174,
      strictPort: false,
      proxy: { '/api': { ...proxy, target: `http://127.0.0.1:${(backend.address() as AddressInfo).port}` } },
    },
  })
  try {
    await frontend.listen()
    const origin = `http://127.0.0.1:${(frontend.httpServer!.address() as AddressInfo).port}`
    const normal = await request.put(`${origin}/api/system/ai`, { headers: { Origin: origin }, data: {} })
    expect(normal.status()).toBe(200)
    expect(await normal.json()).toEqual({ host: new URL(origin).host, origin })
    const external = await request.put(`${origin}/api/system/ai`, { headers: { Origin: 'https://untrusted.example' }, data: {} })
    expect(external.status()).toBe(403)
  } finally {
    await frontend.close()
    await new Promise<void>((resolve, reject) => backend.close(error => error ? reject(error) : resolve()))
  }
})
