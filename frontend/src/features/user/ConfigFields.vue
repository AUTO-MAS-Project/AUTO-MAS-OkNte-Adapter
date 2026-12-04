<script setup lang="ts">
import { computed } from 'vue'
import { UndoOutlined } from '@ant-design/icons-vue'
import { NoData, SectionCard } from '@auto-mas/ui'
import { isFieldVisibleInScope, type ConfigField, type JsonValue } from '../../shared/configTypes'
import type { PluginPanelContext } from '@auto-mas/host'
import { translateEditorLabel } from '../../shared/editorLabels'
import ValueControl from './ValueControl.vue'

const props = withDefaults(
  defineProps<{
    fields: ConfigField[]
    path?: string[]
    getValue: (path: string[], fallback?: JsonValue) => JsonValue | undefined
    isOverridden?: (path: string[]) => boolean
    invalid: Record<string, string>
    labels: Record<string, string>
    panel: PluginPanelContext
    disabled?: boolean
  }>(),
  { path: () => [], disabled: false }
)

const t = (key: string, params?: Record<string, string | number>) => translateEditorLabel(props.panel, key, params)

const emit = defineEmits<{
  change: [path: string[], value: JsonValue]
  inherit: [path: string[]]
  invalid: [path: string[], text?: string]
}>()

const fieldsByName = computed(() => new Map(props.fields.map(field => [field.name, field])))
const visible = computed(() =>
  props.fields.filter(field =>
    isFieldVisibleInScope(field.name, props.fields, name =>
      props.getValue([...props.path, name], fieldsByName.value.get(name)?.value)
    )
  )
)
const fieldPath = (name: string) => [...props.path, name]
</script>

<template>
  <div class="oknte-fields-list">
    <NoData v-if="!visible.length" :description="t('fields.empty')" />
    <div v-for="field in visible" :key="field.name" class="oknte-field-entry">
      <SectionCard
        v-if="field.children"
        variant="sub"
        :title="field.label || field.name"
        :subtitle="field.description || undefined"
      >
        <ConfigFields
          :fields="field.children"
          :path="fieldPath(field.name)"
          :panel="panel"
          :get-value="getValue"
          :is-overridden="isOverridden"
          :invalid="invalid"
          :labels="labels"
          :disabled="disabled"
          @change="(nextPath, nextValue) => emit('change', nextPath, nextValue)"
          @inherit="nextPath => emit('inherit', nextPath)"
          @invalid="(nextPath, text) => emit('invalid', nextPath, text)"
        />
      </SectionCard>
      <ValueControl
        v-else
        :field="field"
        :value="getValue(fieldPath(field.name), field.value)"
        :panel="panel"
        :labels="labels"
        :invalid="invalid[JSON.stringify(fieldPath(field.name))]"
        :disabled="disabled"
        @change="nextValue => emit('change', fieldPath(field.name), nextValue)"
        @invalid="text => emit('invalid', fieldPath(field.name), text)"
      />
      <a-button
        v-if="isOverridden?.(fieldPath(field.name))"
        type="link"
        size="small"
        class="oknte-inherit-btn"
        :disabled="disabled"
        @click="emit('inherit', fieldPath(field.name))"
      >
        <template #icon><UndoOutlined /></template>
        {{ t('plan.inheritField', { field: field.label || field.name }) }}
      </a-button>
    </div>
  </div>
</template>
