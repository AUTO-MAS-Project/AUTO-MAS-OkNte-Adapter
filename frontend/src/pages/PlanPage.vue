<script setup lang="ts">
import type { HostPluginPanelContext } from '../shared/bridge'
import PlanPanel from '../features/plan/PlanPanel.vue'

defineProps<{ panel: HostPluginPanelContext }>()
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
