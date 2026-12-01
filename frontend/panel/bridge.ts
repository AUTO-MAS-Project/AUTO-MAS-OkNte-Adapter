import { computed, onScopeDispose, ref, type ComputedRef } from 'vue'
import zh from '../../src/auto_mas_oknte_adapter/i18n/zh-CN.json'
import en from '../../src/auto_mas_oknte_adapter/i18n/en-US.json'
import ja from '../../src/auto_mas_oknte_adapter/i18n/ja-JP.json'
import type { JsonValue } from './configTypes'

export type ConfigValue = JsonValue
export type Config = Record<string, Record<string, ConfigValue>>
export type Target = {
  kind: 'script' | 'setup' | 'user' | 'plan' | 'settings' | 'notification' | 'tools'
  pluginId?: string | null
  channelId?: string | null
  scriptId: string | null
  userId: string | null
  planId: string | null
  day?: string
  configUid: string
}
export type Method = 'GET' | 'POST' | 'PUT' | 'DELETE' | 'PATCH'
export type Change = { group: string; field: string; value: ConfigValue }
export type Filters = { name: string; extensions: string[] }[]
type Failure = { code?: number; message?: string; updatedFiles?: string[] }
export type Reply<T> = {
  ok: boolean
  status: number
  data: T & Failure & { detail?: string | Failure }
}

export interface HostPluginPanelContext {
  readonly target: Target
  readonly surface: Target['kind']
  readonly locale: ComputedRef<string>
  readonly locked: ComputedRef<boolean>
  readonly busy: ComputedRef<boolean>
  readonly values: ComputedRef<Config>
  readonly fieldErrors: ComputedRef<Record<string, string>>
  readonly configRevision: ComputedRef<number>
  t: (key: string, params?: Record<string, unknown>) => string
  request: (method: string, path: string, body?: unknown) => Promise<Reply<unknown>>
  saveConfig: (
    changes: Change[],
    phase?: 'draft' | 'commit'
  ) => Promise<{ ok: boolean; code?: string; message?: string }>
  pickPath: (options: {
    mode: 'file' | 'folder'
    title?: string
    defaultPath?: string
    filters?: Filters
  }) => Promise<{ cancelled?: boolean; path?: string | null; ok?: boolean; code?: string }>
  confirm: (options: {
    title?: string
    message: string
    confirmText?: string
    cancelText?: string
    danger?: boolean
  }) => Promise<{ confirmed: boolean }>
  notify: (severity: 'info' | 'success' | 'warning' | 'error', message: string) => void
  onConfigReloaded: (listener: (revision: number) => void) => () => void
}

const prefix = 'plugins.oknte_adapter.'
const catalogs: Record<string, Record<string, string>> = { 'zh-CN': zh, 'en-US': en, 'ja-JP': ja }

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
    const base = host.values.value ?? {}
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
    const currentLocale = localeCode.value
    const isConfig = key.startsWith('config.')
    const localKey = isConfig
      ? key.includes('.options.')
        ? key
        : key + '.label'
      : 'panel.' + key
    const hostKey = isConfig ? localKey.slice('config.'.length) : localKey
    const translated = host.t(hostKey, Object.keys(params).length ? params : undefined)
    if (translated && translated !== hostKey) return translated
    const catalog =
      catalogs[currentLocale] ??
      (currentLocale.startsWith('zh') ? zh : currentLocale.startsWith('ja') ? ja : en)
    const fallback = catalog[prefix + localKey] ?? key
    return fallback.replace(/\{(\w+)\}/g, (token, name) => String(params[name] ?? token))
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
    const reply = (await host.request(method, `/editor/${path}${suffix}`, body)) as Reply<T>
    if (!reply.ok || (reply.data?.code !== undefined && reply.data.code !== 200)) {
      const detail = reply.data?.detail
      const message = typeof detail === 'string' ? detail : detail?.message
      throw new PanelRequestError(
        reply.status,
        message || reply.data?.message || `HTTP ${reply.status}`,
        typeof detail === 'object' ? (detail?.updatedFiles ?? []) : []
      )
    }
    return reply.data
  }

  async function save(changes: Change[]) {
    const result = await host.saveConfig(changes, 'commit')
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
