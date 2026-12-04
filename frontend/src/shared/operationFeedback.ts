import { computed, ref, type InjectionKey } from 'vue'
import type { PluginPanelContext } from '@auto-mas/host'

export const operationFeedbackKey: InjectionKey<ReturnType<typeof createOperationFeedback>> =
  Symbol('oknteOperationFeedback')

export function createOperationFeedback(notify: PluginPanelContext['notify']) {
  const active = ref(0)
  const working = computed(() => active.value > 0)
  const error = ref('')
  const status = ref('')

  async function run(operation: () => Promise<void>) {
    active.value++
    error.value = ''
    status.value = ''
    try {
      await operation()
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : String(cause)
      error.value = message
      notify('error', message)
    } finally {
      active.value--
    }
  }

  return { working, error, status, run }
}
