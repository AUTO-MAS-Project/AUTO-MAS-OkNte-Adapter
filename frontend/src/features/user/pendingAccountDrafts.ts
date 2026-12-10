import type { PluginPanelTarget } from '@auto-mas/host'
import type { ConfigBatch } from './editorTypes'

export type PendingAccountDraft = {
  changes: ConfigBatch
  invalid: Record<string, Record<string, string>>
  failed: boolean
}

/** 按 scriptId:userId 隔离保存尚未确认落盘的账号草稿，避免宿主切换账号同步销毁上下文时丢失改动。 */
const pendingDrafts = new Map<string, PendingAccountDraft>()

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

export function accountDraftKey(target: PluginPanelTarget): string | null {
  if (target.kind !== 'user' || !target.scriptId || !target.userId) return null
  return `${target.scriptId}:${target.userId}`
}

export function readPendingAccountDraft(key: string | null): PendingAccountDraft | undefined {
  if (!key) return undefined
  const draft = pendingDrafts.get(key)
  return draft ? clone(draft) : undefined
}

export function writePendingAccountDraft(key: string | null, draft: PendingAccountDraft) {
  if (!key) return
  const hasChanges = Object.keys(draft.changes).length > 0
  const hasInvalid = Object.values(draft.invalid).some(file => Object.keys(file).length > 0)
  if (!hasChanges && !hasInvalid) {
    pendingDrafts.delete(key)
    return
  }
  pendingDrafts.set(key, clone(draft))
}

export function clearPendingAccountDraft(key: string | null) {
  if (key) pendingDrafts.delete(key)
}
