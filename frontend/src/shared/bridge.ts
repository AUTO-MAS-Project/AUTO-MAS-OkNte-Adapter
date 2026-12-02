import { computed, onScopeDispose, ref } from 'vue'
import type {
  PluginPanelChange,
  PluginPanelContext,
  PluginPanelTarget,
} from '@auto-mas/host'
import type { JsonValue } from './configTypes'

export type ConfigValue = JsonValue
export type Config = Record<string, Record<string, ConfigValue>>
export type Target = PluginPanelTarget
export type Method = 'GET' | 'POST' | 'PUT' | 'DELETE' | 'PATCH'
export type Change = { group: string; field: string; value: ConfigValue }
export type Filters = { name: string; extensions: string[] }[]
type Failure = { code?: number; message?: string; updatedFiles?: string[] }

export type HostPluginPanelContext = PluginPanelContext

export class PanelRequestError extends Error {
  constructor(
    readonly status: number,
    message: string,
    readonly updatedFiles: string[]
  ) {
    super(message)
  }
}

export function usePanel(host: HostPluginPanelContext) {
  const working = ref(false)
  const error = ref('')
  const status = ref('')
  const localOverrides = ref<Config>({})

  const offReload = host.onConfigReloaded(() => {
    localOverrides.value = {}
  })
  onScopeDispose(offReload)

  const config = computed<Config>(() => {
    const base = (host.values.value ?? {}) as unknown as Config
    const overrides = localOverrides.value
    const groups = Object.keys(overrides)
    if (!groups.length) return base
    const merged: Config = { ...base }
    for (const group of groups) {
      merged[group] = { ...base[group], ...overrides[group] }
    }
    return merged
  })

  const localeCode = computed(() => host.locale.value)
  const target = computed(() => host.target)
  const disabled = computed(() => host.locked.value || host.busy.value || working.value)
  const requestedPlanDay = computed(() =>
    host.target.kind === 'plan' ? host.target.day : undefined
  )

  function t(key: string, params: Record<string, string | number> = {}) {
    // 依赖 localeCode 保证语言切换时响应式刷新
    void localeCode.value
    const isConfig = key.startsWith('config.')
    const localKey = isConfig
      ? key.includes('.options.')
        ? key
        : key + '.label'
      : 'panel.' + key
    const hostKey = isConfig ? localKey.slice('config.'.length) : localKey
    const translated = host.t(hostKey, Object.keys(params).length ? params : undefined)
    // 宿主对缺失词条原样回传键名，此时退回调用方提供的键
    if (!translated || translated === hostKey) return key
    return translated.replace(/\{(\w+)\}/g, (token, name) => String(params[name] ?? token))
  }

  function report(cause: unknown) {
    const message = cause instanceof Error ? cause.message : String(cause)
    error.value = message
    host.notify('error', message)
  }

  function notify(message: string, severity: 'info' | 'success' | 'warning' = 'success') {
    host.notify(severity, message)
  }

  function patchLocalConfig(patch: Config) {
    const next: Config = { ...localOverrides.value }
    for (const [group, fields] of Object.entries(patch)) {
      next[group] = { ...next[group], ...fields }
    }
    localOverrides.value = next
  }

  async function run(operation: () => Promise<void>) {
    if (working.value) return
    working.value = true
    error.value = ''
    status.value = ''
    try {
      await operation()
    } catch (cause) {
      report(cause)
    } finally {
      working.value = false
    }
  }

  async function editor<T>(method: Method, suffix = '', body?: unknown): Promise<T> {
    const active = host.target
    const path =
      active.kind === 'plan'
        ? `plan/${active.planId}`
        : active.userId
          ? `user/${active.scriptId}/${active.userId}`
          : `script/${active.scriptId}`
    const reply = await host.request(method, `/editor/${path}${suffix}`, body)
    // 宿主失败时把 detail 收在响应体里，SDK 只声明了字符串形态，这里按联合类型读取。
    const data = reply.data as unknown as Failure & { detail?: string | Failure }
    if (!reply.ok || (data?.code !== undefined && data.code !== 200)) {
      const detail = data?.detail
      const message = typeof detail === 'string' ? detail : detail?.message
      throw new PanelRequestError(
        reply.status,
        message || data?.message || `HTTP ${reply.status}`,
        typeof detail === 'object' ? (detail?.updatedFiles ?? []) : []
      )
    }
    return data as unknown as T
  }

  async function save(changes: Change[]) {
    const result = await host.saveConfig(
      changes as unknown as PluginPanelChange[],
      'commit'
    )
    if (!result.ok) throw new Error(result.message || t('common.saveFailed'))
    if (Object.keys(localOverrides.value).length) {
      const next: Config = { ...localOverrides.value }
      for (const { group, field } of changes) {
        if (next[group] && field in next[group]) {
          const groupCopy = { ...next[group] }
          delete groupCopy[field]
          if (Object.keys(groupCopy).length) next[group] = groupCopy
          else delete next[group]
        }
      }
      localOverrides.value = next
    }
  }

  function saveField(group: string, field: string, value: ConfigValue) {
    return save([{ group, field, value }])
  }

  function value(group: string, field: string) {
    return config.value[group]?.[field]
  }

  function fieldError(group: string, field: string) {
    return host.fieldErrors.value[`${group}.${field}`]
  }

  async function pickPath(mode: 'file' | 'folder', defaultPath?: string, filters?: Filters) {
    const reply = await host.pickPath({ mode, defaultPath, filters })
    return reply.path ?? null
  }

  async function confirm(message: string, danger = true) {
    return (await host.confirm({ message, danger })).confirmed
  }

  return {
    host,
    config,
    locale: localeCode,
    target,
    disabled,
    working,
    error,
    status,
    requestedPlanDay,
    t,
    report,
    notify,
    patchLocalConfig,
    run,
    editor,
    save,
    saveField,
    value,
    fieldError,
    pickPath,
    confirm,
  }
}

export type Panel = ReturnType<typeof usePanel>
