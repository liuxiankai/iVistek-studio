import type { Page } from '@playwright/test'

/** Pace a real fragmented MP4 fixture like a live network response (no codec mocks). */
export async function pacePreview(page: Page) {
  await page.addInitScript(() => {
    const original = window.fetch.bind(window)
    window.fetch = async (...args: Parameters<typeof fetch>) => {
      const response = await original(...args)
      if (!String(args[0]).endsWith('/preview/video') || !response.headers.get('Content-Type')?.includes('video/mp4')) return response
      const bytes = new Uint8Array(await response.arrayBuffer())
      const parts: Uint8Array[] = []
      let start = 0, position = 0
      while (position < bytes.length) {
        const size = new DataView(bytes.buffer).getUint32(position)
        if (size < 8 || position + size > bytes.length) throw new Error('Invalid MP4 fixture')
        const type = String.fromCharCode(...bytes.slice(position + 4, position + 8))
        position += size
        if (type === 'mdat') { parts.push(bytes.slice(start, position)); start = position }
      }
      let index = 0, cancelled = false
      const stream = new ReadableStream<Uint8Array>({
        async pull(controller) {
          if (Reflect.get(window, 'stallPreview') && index >= 15) return new Promise(() => {})
          await new Promise(resolve => setTimeout(resolve, 40))
          if (cancelled) return
          if (index < parts.length) controller.enqueue(parts[index++]!)
          else controller.close()
        },
        cancel() { cancelled = true; Reflect.set(window, 'previewCancelled', true) },
      })
      return new Response(stream, {headers: {'Content-Type': 'video/mp4'}})
    }
  })
}
