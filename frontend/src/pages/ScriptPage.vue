<script setup lang="ts">
import { computed } from 'vue'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import ScriptPanel from '../features/script/ScriptPanel.vue'
import { translateEditorLabel } from '../shared/editorLabels'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const t = (key: string, params?: Record<string, string>) => translateEditorLabel(panel, key, params)
const gameExe = String.raw`Client\WindowsNoEditor\HT\Binaries\Win64\HTGame.exe`
const launcherExe = String.raw`NTELauncher\NTEGame.exe`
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
    <a-alert type="info" show-icon :message="t('script.pcPathsTitle')">
      <template #description>
        <ul class="oknte-path-hints">
          <li>
            <strong>{{ t('script.pcGameExeLabel') }}</strong>
            {{ t('script.pcGameExeHint', { path: gameExe }) }}
          </li>
          <li>
            <strong>{{ t('script.pcLauncherLabel') }}</strong>
            {{ t('script.pcLauncherHint', { path: launcherExe, rootExe: 'NTELauncher.exe' }) }}
          </li>
        </ul>
      </template>
    </a-alert>
    <ScriptPanel :panel="panel" />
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

.oknte-path-hints {
  margin-block: 0;
  padding-inline-start: 1.25em;
  overflow-wrap: anywhere;
}
</style>
