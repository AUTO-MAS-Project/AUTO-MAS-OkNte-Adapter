<script setup lang="ts">
import { computed } from 'vue'
import {
  BasicInfoBlock,
  type BasicInfoExtraField,
  ConfigSourceBlock,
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
  { field: 'Id', hint: t('user.idHint'), placeholder: t('user.idPlaceholder'), grid: { xs: 24, md: 8, startRow: true } },
  { field: 'Password', type: 'password', hint: t('user.passwordHint'), placeholder: t('user.passwordPlaceholder'), grid: { xs: 24, md: 8 } },
  { field: 'Resource', type: 'select', hint: t('user.resourceHint'), placeholder: t('user.resourcePlaceholder'),
    grid: { xs: 24, md: 8 }, options: [{ value: '官服', label: t('config.Info.Resource.options.官服') }] },
])
const sources = computed(() => ([
  { value: 'shared', icon: 'file' },
  { value: 'independent', icon: 'database' },
  { value: 'native', icon: 'setting' },
] as const).map(({ value, icon }) => ({
  value, icon, title: t('config.Info.Base.options.' + value), description: t('user.source.' + value),
})))
</script>

<template>
  <div class="oknte-page">
    <BasicInfoBlock :panel="panel" :extra-fields="accountFields" />
    <ConfigSourceBlock
      :panel="panel"
      :options="sources"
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
