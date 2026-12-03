<script setup lang="ts">
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import PlanPanel from '../features/plan/PlanPanel.vue'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
</script>

<template>
  <div class="oknte-page">
    <PlanPanel :panel="panel" />
  </div>
</template>

<style scoped>
.oknte-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
</style>
