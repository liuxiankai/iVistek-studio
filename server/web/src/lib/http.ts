let workspace = ''
export function setRequestWorkspace(id: string) {
  workspace = id
}

export class HttpError extends Error {
  constructor(
    message: string,
    public readonly status: number,
  ) {
    super(message)
  }
}

export async function request<T>(
  path: string,
  options: RequestInit & { timeoutMs?: number } = {},
): Promise<T> {
  const { timeoutMs = 30000, ...init } = options
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      ...init,
      headers: {
        ...(workspace ? { 'X-Workspace': workspace } : {}),
        ...(typeof options.body === 'string' ? { 'Content-Type': 'application/json' } : {}),
        ...options.headers,
      },
      signal: AbortSignal.any([
        ...(options.signal ? [options.signal] : []),
        AbortSignal.timeout(timeoutMs),
      ]),
    })
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') throw error
    throw new Error('连接服务端失败或请求超时，请检查连接后重试。', { cause: error })
  }
  if (!response.ok) {
    if (response.status === 401 && !path.startsWith('/account/') && workspace)
      window.dispatchEvent(new Event('ivistek-session-expired'))
    const body: unknown = await response.json().catch(() => null)
    const message =
      body && typeof body === 'object' && 'message' in body && typeof body.message === 'string'
        ? body.message
        : '操作未完成，请稍后重试。'
    throw new HttpError(message, response.status)
  }
  if (response.status === 204) return undefined as T
  return response.json() as Promise<T>
}

export function message(error: unknown): string {
  return error instanceof Error ? error.message : '操作失败，请稍后重试。'
}
