<script setup lang="ts">
import { GameBindingBlock } from '@auto-mas/blocks'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import ScriptPanel from '../features/script/ScriptPanel.vue'
import { translateEditorLabel } from '../shared/editorLabels'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const t = (key: string, params?: Record<string, string>) => translateEditorLabel(panel, key, params)
const gameExe = String.raw`Client\WindowsNoEditor\HT\Binaries\Win64\HTGame.exe`
const launcherExe = String.raw`NTELauncher\NTEGame.exe`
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
            <strong>{{ t('config.Game.Path') }}</strong>
            {{ t('script.pcLauncherHint', { path: launcherExe, rootExe: 'NTELauncher.exe' }) }}
          </li>
        </ul>
      </template>
    </a-alert>
    <ScriptPanel :panel="panel" />
    <GameBindingBlock :panel="panel" />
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
