import type { PluginPanelContext } from '@auto-mas/host'

export class PanelRequestError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly updatedFiles: string[]
  ) {
    super(message)
  }
}

export async function requestEditor<T>(
  panel: PluginPanelContext,
  method: 'GET' | 'POST' | 'PUT',
  suffix = '',
  body?: unknown
): Promise<T> {
  const active = panel.target
  const path =
    active.kind === 'plan'
      ? `plan/${active.planId}`
      : active.userId
        ? `user/${active.scriptId}/${active.userId}`
        : `script/${active.scriptId}`
  const reply = await panel.request<T>(method, `/editor/${path}${suffix}`, body)
  // 宿主失败时把 detail 收在响应体里，SDK 只声明了字符串形态，这里按联合类型读取。
  const data = reply.data
  if (!reply.ok || (data?.code !== undefined && data.code !== 200)) {
    const detail: unknown = data?.detail
    const nested = detail && typeof detail === 'object' ? detail : undefined
    const message =
      typeof detail === 'string'
        ? detail
        : nested && 'message' in nested && typeof nested.message === 'string'
          ? nested.message
          : undefined
    const files = nested && 'updatedFiles' in nested ? nested.updatedFiles : undefined
    throw new PanelRequestError(
      reply.status,
      message || data?.message || `HTTP ${reply.status}`,
      Array.isArray(files) ? files.filter((file): file is string => typeof file === 'string') : []
    )
  }
  return data
}
