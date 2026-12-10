<script setup lang="ts">
import { computed } from 'vue'
import { GameBindingBlock } from '@auto-mas/blocks'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import ScriptPanel from '../features/script/ScriptPanel.vue'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const canEditNative = computed(() =>
  panel.groups.value
    .find(group => group.name === 'action')
    ?.hints.some(
      hint => 'field' in hint && hint.field === 'edit_native' && 'editable' in hint && hint.editable
    )
)
</script>

<template>
  <div class="oknte-page">
    <ScriptPanel :panel="panel" />
    <GameBindingBlock :panel="panel" />
    <div v-if="canEditNative">
      <a-button
        :disabled="panel.locked.value || panel.busy.value || panel.nativeSessionActive?.value"
        :loading="panel.nativeSessionLoading?.value"
        @click="panel.startNativeSession?.()"
      >
        {{ panel.t('core.edit.openConfigWindow', { script: 'OK-NTE' }) }}
      </a-button>
    </div>
  </div>
</template>

<style scoped>
.oknte-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
</style>
