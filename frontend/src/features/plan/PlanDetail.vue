<script setup lang="ts">
import { ArrowLeftOutlined, UndoOutlined } from '@ant-design/icons-vue'
import type { PluginPanelContext } from '@auto-mas/host'
import { translateEditorLabel } from '../../shared/editorLabels'
import type { JsonValue } from '../../shared/configTypes'
import ConfigEditor from '../user/ConfigEditor.vue'
import type { ConfigBatch, EditorDetail } from '../user/editorTypes'

const props = defineProps<{
  panel: PluginPanelContext
  detail: EditorDetail & { referenceScriptId: string | null }
  dayLabel: string
  changes: ConfigBatch
  invalid: Record<string, Record<string, string>>
  hasInvalid: boolean
  disabled: boolean
  working: boolean
}>()
const emit = defineEmits<{
  back: []
  reset: []
  change: [file: string, path: string[], value: JsonValue]
  inherit: [file: string, path: string[]]
  invalid: [file: string, path: string[], text?: string]
}>()
const t = (key: string, params?: Record<string, string>) => translateEditorLabel(props.panel, key, params)
</script>

<template>
  <section class="oknte-stack">
    <header class="oknte-detail-header">
      <div>
        <h3>{{ t('plan.detailTitle', { day: dayLabel }) }}</h3>
        <p>{{ detail.referenceScriptId
          ? t('plan.reference', { script: detail.referenceScriptId })
          : t('plan.defaultReference') }}</p>
      </div>
      <a-space wrap>
        <a-button size="small" :disabled="working" @click="emit('back')">
          <template #icon><ArrowLeftOutlined /></template>
          {{ t('plan.back') }}
        </a-button>
        <a-button size="small" danger :disabled="disabled || (!hasInvalid && !Object.keys(changes).length)"
          @click="emit('reset')">
          <template #icon><UndoOutlined /></template>
          {{ t('plan.reset') }}
        </a-button>
      </a-space>
    </header>
    <a-alert type="info" show-icon :message="t('plan.inheritHint')" />
    <a-alert v-if="hasInvalid" type="error" show-icon :message="t('fields.invalidJson')" />
    <ConfigEditor
      :disabled="disabled"
      :panel="panel"
      :detail="detail"
      :changes="changes"
      :invalid="invalid"
      plan
      @change="(file, path, value) => emit('change', file, path, value)"
      @inherit="(file, path) => emit('inherit', file, path)"
      @invalid="(file, path, text) => emit('invalid', file, path, text)"
    />
  </section>
</template>
