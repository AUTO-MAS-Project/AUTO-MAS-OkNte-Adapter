import type { PluginPanelTarget } from '@auto-mas/host'
import type { ConfigBatch } from '../user/editorTypes'

export type PendingPlanDraft = {
  day: string
  changes: ConfigBatch
  invalid: Record<string, Record<string, string>>
}

/** 按 planId 隔离保存尚未落盘的计划详编草稿，避免从宿主左侧切换计划时丢失修改。 */
const pendingPlanDrafts = new Map<string, PendingPlanDraft>()

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

export function planDraftKey(target: PluginPanelTarget): string | null {
  if (target.kind !== 'plan' || !target.planId) return null
  return target.planId
}

export function readPendingPlanDraft(key: string | null): PendingPlanDraft | undefined {
  if (!key) return undefined
  const draft = pendingPlanDrafts.get(key)
  return draft ? clone(draft) : undefined
}

export function writePendingPlanDraft(key: string | null, draft: PendingPlanDraft) {
  if (!key || !draft.day) return
  pendingPlanDrafts.set(key, clone(draft))
}

export function clearPendingPlanDraft(key: string | null) {
  if (key) pendingPlanDrafts.delete(key)
}
