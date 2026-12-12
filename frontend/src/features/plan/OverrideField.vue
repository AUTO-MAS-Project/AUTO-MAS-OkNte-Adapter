<script setup lang="ts">
import { FieldLabelWithHint } from '@auto-mas/ui'
import type { PluginPanelContext } from '@auto-mas/host'
import type { ConfigField, JsonValue } from '../../shared/configTypes'
import { translateEditorLabel } from '../../shared/editorLabels'
import ValueControl from '../user/ValueControl.vue'

const props = defineProps<{
  panel: PluginPanelContext
  field: ConfigField
  labels: Record<string, string>
  value?: JsonValue
  initial?: JsonValue
  invalid?: string
  disabled?: boolean
}>()
const emit = defineEmits<{
  change: [value: JsonValue]
  inherit: []
  invalid: [text?: string]
}>()
const t = (key: string) => translateEditorLabel(props.panel, key)

function toggle() {
  if (props.value !== undefined) emit('inherit')
  else emit('change', props.initial === undefined ? null : props.initial)
}
</script>

<template>
  <div class="oknte-stack">
    <div class="oknte-override-heading">
      <FieldLabelWithHint :text="field.label || field.name" :hint="field.description || undefined" />
      <a-button
        :type="value !== undefined ? 'primary' : 'default'"
        size="small"
        :aria-pressed="value !== undefined"
        :aria-label="(field.label || field.name) + ' · ' + t(value !== undefined ? 'plan.overridden' : 'plan.inherit')"
        :disabled="disabled"
        @click="toggle"
      >
        {{ t(value !== undefined ? 'plan.overridden' : 'plan.inherit') }}
      </a-button>
    </div>
    <ValueControl
      v-if="value !== undefined"
      :field="field"
      :panel="panel"
      :labels="labels"
      :value="value"
      :invalid="invalid"
      :disabled="disabled"
      commit-on-blur
      hide-label
      @change="emit('change', $event)"
      @invalid="emit('invalid', $event)"
    />
  </div>
</template>
