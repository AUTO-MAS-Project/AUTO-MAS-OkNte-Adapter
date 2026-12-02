<script setup lang="ts">
import {
  BasicInfoBlock,
  ConfigSourceBlock,
  NotifyBlock,
  ScriptHooksBlock,
} from '@auto-mas/blocks'
import type { HostPluginPanelContext } from '../shared/bridge'
import UserPanel from '../features/user/UserPanel.vue'

defineProps<{ panel: HostPluginPanelContext }>()
</script>

<template>
  <div class="oknte-page">
    <BasicInfoBlock :panel="panel" :extra-fields="['Id', 'Password']" />
    <ConfigSourceBlock :panel="panel" />
    <UserPanel :panel="panel" />
    <ScriptHooksBlock :panel="panel" />
    <NotifyBlock :panel="panel" />
  </div>
</template>

<style scoped>
.oknte-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
</style>
