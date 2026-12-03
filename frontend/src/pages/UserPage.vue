<script setup lang="ts">
import {
  BasicInfoBlock,
  ConfigSourceBlock,
  NotifyBlock,
  ScriptHooksBlock,
} from '@auto-mas/blocks'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import UserPanel from '../features/user/UserPanel.vue'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
</script>

<template>
  <div class="oknte-page">
    <BasicInfoBlock :panel="panel" :extra-fields="['Id', 'Password']" />
    <ConfigSourceBlock
      :panel="panel"
      :base-binding="{ group: 'Info', field: 'Base' }"
      :quick-config-binding="{ group: 'Info', field: 'IfQuickConfig' }"
    />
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
