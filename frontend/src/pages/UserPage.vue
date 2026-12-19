<script setup lang="ts">
import { computed } from 'vue'
import {
  BasicInfoBlock,
  type BasicInfoExtraField,
  ConfigSourceBlock,
  GameBindingBlock,
  NotifyBlock,
  ScriptHooksBlock,
} from '@auto-mas/blocks'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { translateEditorLabel } from '../shared/editorLabels'
import UserPanel from '../features/user/UserPanel.vue'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const t = (key: string) => translateEditorLabel(panel, key)
const accountFields = computed<BasicInfoExtraField[]>(() => [
  { field: 'id', hint: t('user.idHint'), placeholder: t('user.idPlaceholder'), grid: { xs: 24, md: 8, startRow: true } },
  { field: 'password', type: 'password', hint: t('user.passwordHint'), placeholder: t('user.passwordPlaceholder'), grid: { xs: 24, md: 8 } },
  { field: 'server', type: 'select', hint: t('user.resourceHint'), placeholder: t('user.resourcePlaceholder'),
    grid: { xs: 24, md: 8 }, options: [{ value: '官服', label: t('config.info.server.options.官服') }] },
])
const sources = computed(() => ([
  { value: 'shared', icon: 'file' },
  { value: 'independent', icon: 'database' },
  { value: 'native', icon: 'setting' },
] as const).map(({ value, icon }) => ({
  value, icon, title: t('config.info.mode.options.' + value), description: t('user.source.' + value),
})))
</script>

<template>
  <div class="oknte-page">
    <BasicInfoBlock :panel="panel" :extra-fields="accountFields" />
    <GameBindingBlock :panel="panel" />
    <ConfigSourceBlock
      :panel="panel"
      :options="sources"
      :base-binding="{ group: 'info', field: 'mode' }"
      :quick-config-binding="{ group: 'info', field: 'if_quick_config' }"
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
