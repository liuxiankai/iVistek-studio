import { request } from '../../lib/http'

export async function cameraSample(base: string, device: string, camera: string) {
  const reply = await request<{ image: string }>(
    base + '/devices/' + device + '/cameras/' + camera + '/snapshot',
    { method: 'POST' },
  )
  return new Blob([Uint8Array.from(atob(reply.image), (c) => c.charCodeAt(0))], {
    type: 'image/jpeg',
  })
}
