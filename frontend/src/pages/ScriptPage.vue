<script setup lang="ts">
import { GameBindingBlock } from '@auto-mas/blocks'
import type { HostPluginPanelContext } from '../shared/bridge'
import ScriptPanel from '../features/script/ScriptPanel.vue'

defineProps<{ panel: HostPluginPanelContext }>()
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
