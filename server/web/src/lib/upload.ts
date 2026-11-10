/** XHR exposes byte progress while the shared fetch helper handles ordinary requests. */
export function uploadFile(
  path: string,
  file: File,
  signal: AbortSignal,
  progress: (percentage: number, loaded: number, total: number) => void,
  timeoutMs = 30 * 60 * 1000,
): Promise<void> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    const abort = () => xhr.abort()
    const cleanup = () => signal.removeEventListener('abort', abort)
    xhr.open('PUT', `/api${path}`)
    xhr.timeout = timeoutMs
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0)
        progress(
          Math.min(100, Math.floor((event.loaded / event.total) * 100)),
          event.loaded,
          event.total,
        )
    }
    xhr.onload = () => {
      cleanup()
      if (xhr.status >= 200 && xhr.status < 300) return resolve()
      let detail = '文件上传失败，请稍后重试。'
      try {
        const body: unknown = JSON.parse(xhr.responseText)
        if (
          body &&
          typeof body === 'object' &&
          'message' in body &&
          typeof body.message === 'string'
        )
          detail = body.message
      } catch {
        /* A gateway may return a non-JSON error. */
      }
      reject(new Error(detail))
    }
    xhr.onerror = xhr.ontimeout = () => {
      cleanup()
      reject(new Error('文件上传连接中断或超时，请检查网络后重试。'))
    }
    xhr.onabort = () => {
      cleanup()
      reject(new DOMException('上传已停止', 'AbortError'))
    }
    if (signal.aborted) {
      reject(new DOMException('上传已停止', 'AbortError'))
      return
    }
    signal.addEventListener('abort', abort, { once: true })
    xhr.send(file)
  })
}
