import { computed, ref, shallowRef } from 'vue'
import zh from '../../src/auto_mas_oknte_adapter/i18n/zh-CN.json'
import en from '../../src/auto_mas_oknte_adapter/i18n/en-US.json'
import ja from '../../src/auto_mas_oknte_adapter/i18n/ja-JP.json'
import type { JsonValue } from './configTypes'

export type ConfigValue = JsonValue
type Config = Record<string, Record<string, ConfigValue>>
type Snapshot = { config: Config }
type Target =
  | { kind: 'script' | 'user'; scriptId: string; userId: string | null }
  | { kind: 'plan'; planId: string; day?: string }
type State = { locale: string; i18nRevision: number; locked: boolean; busy: boolean }
type Method = 'GET' | 'POST' | 'PUT'
type Change = { group: string; field: string; value: ConfigValue }
type Filters = { name: string; extensions: string[] }[]
type Failure = { code?: number; message?: string; updatedFiles?: string[] }
type Reply<T> = { ok: boolean; status: number; data: T & Failure & { detail?: string | Failure } }

declare function connectPanel(): {
  getContext(): Promise<State & Snapshot & { target: Target }>
  translate(keys: string[]): Promise<{ messages: Record<string, string> }>
  request<T>(method: Method, path: string, body?: unknown): Promise<Reply<T>>
  saveConfig(changes: Change[], phase: 'commit'): Promise<{ ok: boolean; message?: string }>
  pickPath(options: { mode: 'file' | 'folder'; defaultPath?: string; filters?: Filters }): Promise<{ path: string | null }>
  confirm(options: { message: string; danger?: boolean }): Promise<{ confirmed: boolean }>
  onConfigReloaded(callback: (snapshot: Snapshot) => void): () => void
  onStateChange(callback: (state: State) => void): () => void
}

const prefix = 'plugins.oknte_adapter.'
const catalogs: Record<string, Record<string, string>> = { 'zh-CN': zh, 'en-US': en, 'ja-JP': ja }
const keys = Object.keys(zh).map(key => key.slice(prefix.length))

export class PanelRequestError extends Error {
  constructor(readonly status: number, message: string, readonly updatedFiles: string[]) {
    super(message)
  }
}

export function usePanel() {
  const sdk = connectPanel()
  const config = shallowRef<Config>({})
  const state = shallowRef<State>()
  const target = shallowRef<Target>()
  const messages = shallowRef<Record<string, string>>({})
  const working = ref(false)
  const error = ref('')
  const status = ref('')
  const disabled = computed(() => !state.value || state.value.locked || state.value.busy || working.value)
  let translationVersion = 0
  let snapshotVersion = 0

  function t(key: string, params: Record<string, string | number> = {}) {
    const localKey = key.startsWith('config.') ? (key.includes('.options.') ? key : key + '.label') : 'panel.' + key
    const catalog = catalogs[state.value?.locale ?? 'zh-CN'] ?? en
    return (messages.value[localKey] || catalog[prefix + localKey] || key)
      .replace(/\{(\w+)\}/g, (token, name) => String(params[name] ?? token))
  }

  async function applyState(next: State) {
    const previous = state.value
    state.value = next
    if (previous?.locale === next.locale && previous.i18nRevision === next.i18nRevision) return
    document.documentElement.lang = next.locale
    messages.value = {}
    const version = ++translationVersion
    const result = await sdk.translate(keys)
    if (version === translationVersion) messages.value = result.messages
  }

  function report(cause: unknown) {
    error.value = cause instanceof Error ? cause.message : String(cause)
  }

  async function initialize() {
    const initial = await sdk.getContext()
    target.value = initial.target
    config.value = initial.config
    sdk.onConfigReloaded(snapshot => {
      snapshotVersion++
      config.value = snapshot.config
    })
    sdk.onStateChange(next => void applyState(next).catch(report))
    await applyState(initial).catch(report)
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
    const active = target.value
    if (!active) throw new Error(t('common.unavailable'))
    const path = active.kind === 'plan'
      ? `plan/${active.planId}`
      : active.userId
        ? `user/${active.scriptId}/${active.userId}`
        : `script/${active.scriptId}`
    const reply = await sdk.request<T>(method, `/editor/${path}${suffix}`, body)
    if (!reply.ok || (reply.data?.code !== undefined && reply.data.code !== 200)) {
      const detail = reply.data?.detail
      const message = typeof detail === 'string' ? detail : detail?.message
      throw new PanelRequestError(
        reply.status,
        message || reply.data?.message || `HTTP ${reply.status}`,
        typeof detail === 'object' ? detail?.updatedFiles ?? [] : [],
      )
    }
    return reply.data
  }

  async function save(changes: Change[]) {
    const revision = snapshotVersion
    const result = await sdk.saveConfig(changes, 'commit')
    if (!result.ok) throw new Error(result.message || t('common.saveFailed'))
    if (revision === snapshotVersion) {
      const updated = { ...config.value }
      for (const { group, field, value } of changes) {
        updated[group] = { ...updated[group], [field]: value }
      }
      config.value = updated
    }
  }

  return {
    config, disabled, working, error, status, t, initialize, report, run, editor, save,
    requestedPlanDay: computed(() => target.value?.kind === 'plan' ? target.value.day : undefined),
    saveField: (group: string, field: string, value: ConfigValue) => save([{ group, field, value }]),
    value: (group: string, field: string) => config.value[group]?.[field],
    pickPath: async (mode: 'file' | 'folder', defaultPath?: string, filters?: Filters) =>
      (await sdk.pickPath({ mode, defaultPath, filters })).path,
    confirm: async (message: string) => (await sdk.confirm({ message, danger: true })).confirmed,
  }
}

export type Panel = ReturnType<typeof usePanel>
export const input = (event: Event) => event.target as HTMLInputElement
export const selection = (event: Event) => event.target as HTMLSelectElement
