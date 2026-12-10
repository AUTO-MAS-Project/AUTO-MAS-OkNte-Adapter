<script setup lang="ts">
import { computed } from 'vue'
import { FieldLabelWithHint, NoData } from '@auto-mas/ui'
import { isFieldVisibleInScope, isPlainJsonObject, type ConfigField, type JsonValue } from '../../shared/configTypes'
import type { PluginPanelContext } from '@auto-mas/host'
import { translateEditorLabel } from '../../shared/editorLabels'
import OverrideField from '../plan/OverrideField.vue'
import ValueControl from './ValueControl.vue'

const props = withDefaults(
  defineProps<{
    fields: ConfigField[]
    path?: string[]
    getValue: (path: string[], fallback?: JsonValue) => JsonValue | undefined
    getBaseValue?: (path: string[], fallback?: JsonValue) => JsonValue | undefined
    getOverride?: (path: string[]) => JsonValue | undefined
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

function routineItems(value: JsonValue | undefined) {
  return Array.isArray(value)
    ? value.filter(isPlainJsonObject)
    : []
}

function routineOverride(path: string[], id: string) {
  return routineItems(props.getOverride?.(path)).find(item => item.id === id)?.enabled
}

function changeRoutine(field: ConfigField, id: string, enabled?: boolean) {
  const path = fieldPath(field.name)
  const items = new Map(routineItems(props.getOverride?.(path)).map(item => [item.id, item]))
  if (enabled === undefined) items.delete(id)
  else items.set(id, { ...items.get(id), id, enabled })
  const group = field.itemDefinitions?.find(item => item.id === id)?.exclusiveGroup
  if (enabled && group) {
    for (const item of field.itemDefinitions ?? []) {
      if (item.id !== id && item.exclusiveGroup === group) {
        items.set(item.id, { ...items.get(item.id), id: item.id, enabled: false })
      }
    }
  }
  if (items.size) emit('change', path, [...items.values()])
  else emit('inherit', path)
}

function routineField(id: string, label: string): ConfigField {
  return { name: id, label, type: 'boolean', value: false, description: '', options: null, min: null, max: null, step: null }
}

function routineDefault(field: ConfigField, id: string) {
  const inherited = routineItems(getRoutineBase(field)).find(item => item.id === id)
  return inherited?.enabled === true
    || (inherited === undefined && field.itemDefinitions?.find(item => item.id === id)?.defaultEnabled === true)
}

function getRoutineBase(field: ConfigField) {
  return props.getBaseValue?.(fieldPath(field.name), field.value)
}
</script>

<template>
  <div class="oknte-fields-list">
    <NoData v-if="!visible.length" :description="t('fields.empty')" />
    <div v-for="field in visible" :key="field.name" class="oknte-field-entry">
      <div v-if="field.children" class="object-field">
        <h5><FieldLabelWithHint :text="field.label || field.name" :hint="field.description || undefined" /></h5>
        <ConfigFields
          :fields="field.children"
          :path="fieldPath(field.name)"
          :panel="panel"
          :get-value="getValue"
          :get-base-value="getBaseValue"
          :get-override="getOverride"
          :invalid="invalid"
          :labels="labels"
          :disabled="disabled"
          @change="(nextPath, nextValue) => emit('change', nextPath, nextValue)"
          @inherit="nextPath => emit('inherit', nextPath)"
          @invalid="(nextPath, text) => emit('invalid', nextPath, text)"
        />
      </div>
      <template v-else-if="getOverride && field.type === 'routine_items'">
        <OverrideField
          v-for="item in field.itemDefinitions"
          :key="item.id"
          :panel="panel"
          :labels="labels"
          :field="routineField(item.id, item.label)"
          :value="routineOverride(fieldPath(field.name), item.id)"
          :initial="routineDefault(field, item.id)"
          :disabled="disabled"
          @change="next => changeRoutine(field, item.id, next === true)"
          @inherit="changeRoutine(field, item.id)"
        />
        <a-button
          v-for="item in routineItems(getOverride(fieldPath(field.name))).filter(
            item => typeof item.id === 'string' && !field.itemDefinitions?.some(definition => definition.id === item.id)
          )"
          :key="String(item.id)"
          size="small"
          :disabled="disabled"
          @click="changeRoutine(field, String(item.id))"
        >
          {{ t('plan.inheritField', { field: String(item.id) }) }}
        </a-button>
      </template>
      <OverrideField
        v-else-if="getOverride"
        :panel="panel"
        :labels="labels"
        :field="field"
        :value="getOverride(fieldPath(field.name))"
        :initial="field.name === '轮换起始日期' && path.includes('anomaly_pilgrimage')
          ? '' : getBaseValue?.(fieldPath(field.name), field.value)"
        :invalid="invalid[JSON.stringify(fieldPath(field.name))]"
        :disabled="disabled"
        @change="next => emit('change', fieldPath(field.name), next)"
        @inherit="emit('inherit', fieldPath(field.name))"
        @invalid="text => emit('invalid', fieldPath(field.name), text)"
      />
      <ValueControl
        v-else
        :field="field"
        :value="getValue(fieldPath(field.name), field.value)"
        :panel="panel"
        :labels="labels"
        :invalid="invalid[JSON.stringify(fieldPath(field.name))]"
        :disabled="disabled"
        commit-on-blur
        @change="nextValue => emit('change', fieldPath(field.name), nextValue)"
        @invalid="text => emit('invalid', fieldPath(field.name), text)"
      />
    </div>
  </div>
</template>
