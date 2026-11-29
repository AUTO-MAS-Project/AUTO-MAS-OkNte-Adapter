<script setup lang="ts">
import { computed } from 'vue'
import { isFieldVisibleInScope, type ConfigField, type JsonValue } from './configTypes'
import type { Panel } from './bridge'
import ValueControl from './ValueControl.vue'

const props = withDefaults(defineProps<{
  fields: ConfigField[]
  path?: string[]
  getValue: (path: string[], fallback?: JsonValue) => JsonValue | undefined
  isOverridden?: (path: string[]) => boolean
  invalid: Record<string, string>
  labels: Record<string, string>
  panel: Panel
}>(), { path: () => [] })

const emit = defineEmits<{
  change: [path: string[], value: JsonValue]
  inherit: [path: string[]]
  invalid: [path: string[], text?: string]
}>()

const fieldsByName = computed(() => new Map(props.fields.map(field => [field.name, field])))
const visible = computed(() => props.fields.filter(field =>
  isFieldVisibleInScope(field.name, props.fields, name =>
    props.getValue([...props.path, name], fieldsByName.value.get(name)?.value),
  ),
))
const fieldPath = (name: string) => [...props.path, name]
</script>

<template>
  <div class="config-fields">
    <p v-if="!visible.length" class="field-hint">{{ panel.t('fields.empty') }}</p>
    <div v-for="field in visible" :key="field.name" class="stack">
      <fieldset v-if="field.children" class="config-fields">
        <legend>{{ field.label || field.name }}</legend>
        <p v-if="field.description" class="field-hint">{{ field.description }}</p>
        <ConfigFields :fields="field.children" :path="fieldPath(field.name)" :panel="panel"
          :get-value="getValue" :is-overridden="isOverridden" :invalid="invalid" :labels="labels"
          @change="(path, value) => emit('change', path, value)"
          @inherit="path => emit('inherit', path)"
          @invalid="(path, text) => emit('invalid', path, text)" />
      </fieldset>
      <ValueControl v-else :field="field" :value="getValue(fieldPath(field.name), field.value)"
        :panel="panel" :labels="labels" :invalid="invalid[JSON.stringify(fieldPath(field.name))]"
        @change="value => emit('change', fieldPath(field.name), value)"
        @invalid="text => emit('invalid', fieldPath(field.name), text)" />
      <button v-if="isOverridden?.(fieldPath(field.name))" type="button" class="inherit"
        @click="emit('inherit', fieldPath(field.name))">
        {{ panel.t('plan.inheritField', { field: field.label || field.name }) }}
      </button>
    </div>
  </div>
</template>
