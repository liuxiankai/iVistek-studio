/** Feed bounded MP4 fragments to the browser's native H.264 video pipeline. */
export async function playPreviewVideo(video: HTMLVideoElement, url: string, signal: AbortSignal) {
  const type = 'video/mp4; codecs="avc1.42C033"'
  if (!window.MediaSource || !MediaSource.isTypeSupported(type))
    throw new Error('当前浏览器不支持 H.264 视频预览，请使用新版 Chrome 或 Edge。')
  const media = new MediaSource()
  const objectUrl = URL.createObjectURL(media)
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined
  const abort = () => {
    void reader?.cancel().catch(() => {})
    if (video.src === objectUrl) video.pause()
  }
  signal.addEventListener('abort', abort, { once: true })

  function event(target: EventTarget, name: string, action?: () => void) {
    return new Promise<void>((resolve, reject) => {
      const clear = () => {
        target.removeEventListener(name, ready)
        target.removeEventListener('error', failed)
        signal.removeEventListener('abort', aborted)
      }
      const ready = () => {
        clear()
        resolve()
      }
      const failed = () => {
        clear()
        reject(new Error('视频流解码失败，正在重新连接。'))
      }
      const aborted = () => {
        clear()
        reject(new DOMException('Preview stopped', 'AbortError'))
      }
      if (signal.aborted) {
        aborted()
        return
      }
      target.addEventListener(name, ready, { once: true })
      target.addEventListener('error', failed, { once: true })
      signal.addEventListener('abort', aborted, { once: true })
      try {
        action?.()
      } catch (cause) {
        clear()
        reject(cause)
      }
    })
  }

  const opened = event(media, 'sourceopen')
  video.src = objectUrl
  try {
    await opened
    const response = await fetch(url, { signal, cache: 'no-store' })
    signal.throwIfAborted()
    if (!response.ok) {
      const body: unknown = await response.json().catch(() => null)
      throw new Error(
        body && typeof body === 'object' && 'message' in body && typeof body.message === 'string'
          ? body.message
          : '视频连接失败，正在重新连接。',
      )
    }
    if (!response.body || response.status === 204) throw new Error('等待工位提供视频画面。')
    const buffer = media.addSourceBuffer(type)
    reader = response.body.getReader()
    let started = false
    while (!signal.aborted) {
      const { done, value } = await reader.read()
      signal.throwIfAborted()
      if (done) break
      if (value.byteLength > 4 * 1024 * 1024) throw new Error('视频分片超过大小限制。')
      if (buffer.buffered.length && video.currentTime - buffer.buffered.start(0) > 4) {
        // Keep more than one GOP; MSE removal can extend to the next keyframe.
        await event(buffer, 'updateend', () => buffer.remove(0, video.currentTime - 2))
      }
      await event(buffer, 'updateend', () => buffer.appendBuffer(new Uint8Array(value)))
      if (!buffer.buffered.length) continue
      const end = buffer.buffered.end(buffer.buffered.length - 1)
      // Bound live latency and never replay a backlog after a stall.
      if (end - video.currentTime > 1)
        video.currentTime = Math.max(buffer.buffered.start(0), end - 0.3)
      if (!started && end - buffer.buffered.start(0) >= 0.3) {
        started = true
        await video.play()
      }
    }
    if (!signal.aborted && media.readyState === 'open') {
      media.endOfStream()
      // A finite input may still have buffered frames. Do not discard them on EOF.
      if (!started) await video.play()
      if (!video.ended) await event(video, 'ended')
    }
    if (!signal.aborted) throw new Error('视频连接已结束，正在重新连接。')
  } finally {
    signal.removeEventListener('abort', abort)
    await reader?.cancel().catch(() => {})
    if (video.src === objectUrl) {
      video.pause()
      video.removeAttribute('src')
      video.load()
    }
    URL.revokeObjectURL(objectUrl)
  }
}
