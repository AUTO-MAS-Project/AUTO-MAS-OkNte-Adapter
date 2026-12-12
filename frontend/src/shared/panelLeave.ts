import { nextTick } from 'vue'
import type { PluginPanelLeaveContext } from '@auto-mas/host'

export async function commitFocusedField() {
  const field = document.activeElement
  if (field instanceof HTMLElement && field.closest('.mas-plugin-root')) {
    field.blur()
    await nextTick()
  }
}

export async function waitForSave(save: Promise<unknown> | null | undefined, signal: AbortSignal) {
  if (!save || signal.aborted) return
  let abort!: () => void
  const aborted = new Promise<void>(resolve => { abort = resolve })
  signal.addEventListener('abort', abort, { once: true })
  try {
    await Promise.race([save, aborted])
  } finally {
    signal.removeEventListener('abort', abort)
  }
}

export async function confirmDiscard(context: PluginPanelLeaveContext, message: string) {
  try {
    const { confirmed } = await context.confirm({ message, danger: true })
    return confirmed && !context.signal.aborted
  } catch {
    return false
  }
}
