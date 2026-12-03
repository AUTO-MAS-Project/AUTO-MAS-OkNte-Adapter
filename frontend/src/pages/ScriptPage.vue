<script setup lang="ts">
import { GameBindingBlock } from '@auto-mas/blocks'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import ScriptPanel from '../features/script/ScriptPanel.vue'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
</script>

<template>
  <div class="oknte-page">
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
</style>
