<script setup lang="ts">
import { computed, useId } from 'vue'
import { input, selection, type Panel } from './bridge'
import type { ConfigField, JsonValue } from './configTypes'
import OrderedList from './OrderedList.vue'
import RoutineItems from './RoutineItems.vue'

const props = defineProps<{
  field: ConfigField
  value?: JsonValue
  invalid?: string
  panel: Panel
  labels: Record<string, string>
}>()
const emit = defineEmits<{ change: [value: JsonValue]; invalid: [text?: string] }>()
const id = useId()
const t = props.panel.t
const list = computed(() => props.field.type === 'list' || props.field.type === 'string_list')
const multiple = computed(() => props.field.type === 'multi_select' ||
  (list.value && props.field.listMode === 'multiple' && props.field.allowDuplication !== true &&
    Boolean(props.field.options?.length)))
const complexList = computed(() => {
  if (!list.value || !Array.isArray(props.value) || props.field.options?.length) return false
  const types = new Set(props.value.map(item => typeof item))
  return types.has('object') || types.size > 1
})
const numeric = computed(() => ['integer', 'number', 'float'].includes(props.field.type))
const rawOptions = computed(() => {
  const current = multiple.value && Array.isArray(props.value) ? props.value : [props.value]
  const byKey = new Map<string, JsonValue>()
  for (const value of [...(props.field.options ?? []), ...current]) {
    if (value !== undefined) byKey.set(JSON.stringify(value), value)
  }
  return [...byKey]
})
const selected = computed(() => Array.isArray(props.value) ? props.value.map(item => JSON.stringify(item)) : [])
const label = (value: JsonValue) => props.labels[String(value)] ?? (value === null ? 'null' : String(value))

function numberChanged(event: Event) {
  const field = input(event)
  if (field.reportValidity() && Number.isFinite(field.valueAsNumber)) emit('change', field.valueAsNumber)
  else field.value = String(props.value ?? '')
}

function jsonChanged(event: Event) {
  const text = (event.target as HTMLTextAreaElement).value
  try {
    const value = JSON.parse(text)
    if (list.value && !Array.isArray(value)) throw new TypeError('Expected an array')
    if (Array.isArray(value) && props.field.allowDuplication === false &&
      new Set(value.map(item => JSON.stringify(item))).size !== value.length) {
      throw new TypeError('Expected unique list entries')
    }
    emit('change', value)
    emit('invalid')
  } catch {
    emit('invalid', text)
  }
}

async function pick() {
  const spec = props.field.fileSelector
  const filters = spec?.filter?.split(';;').flatMap(group => {
    const match = /^\s*(.*?)\(([^)]+)\)\s*$/.exec(group)
    if (!match) return []
    const extensions = match[2].trim().split(/\s+/).map(pattern =>
      pattern === '*.*' ? '*' : pattern.replace(/^\*?\./, ''),
    )
    return [{ name: match[1].trim() || group, extensions }]
  })
  await props.panel.run(async () => {
    const value = await props.panel.pickPath(spec?.selectorType ?? 'file', String(props.value ?? '') || undefined, filters?.length ? filters : undefined)
    if (value) emit('change', value)
  })
}
</script>

<template>
  <div class="stack">
    <label :for="id">{{ field.label || field.name }}</label>
    <p v-if="field.description" class="field-hint">{{ field.description }}</p>
    <RoutineItems v-if="field.type === 'routine_items'" :field="field" :value="value" :labels="labels"
      :t="t" @change="emit('change', $event)" />
    <select v-else-if="multiple" :id="id" multiple
      @change="emit('change', Array.from(selection($event).selectedOptions, option => JSON.parse(option.value)))">
      <option v-for="[key, option] in rawOptions" :key="key" :value="key" :selected="selected.includes(key)">{{ label(option) }}</option>
    </select>
    <OrderedList v-else-if="list && !complexList" :value="value" :options="field.options" :label="label"
      :allow-duplication="field.allowDuplication" :t="t" @change="emit('change', $event)" />
    <select v-else-if="field.type === 'select'" :id="id" :value="JSON.stringify(value) ?? ''"
      @change="emit('change', JSON.parse(selection($event).value))">
      <option value="" disabled>{{ t('fields.choose') }}</option>
      <option v-for="[key, option] in rawOptions" :key="key" :value="key">{{ label(option) }}</option>
    </select>
    <input v-else-if="field.type === 'boolean'" :id="id" type="checkbox" :checked="value === true"
      @change="emit('change', input($event).checked)" />
    <input v-else-if="numeric" :id="id" type="number" required :value="value"
      :min="field.min ?? undefined" :max="field.max ?? undefined"
      :step="field.step ?? (field.type === 'integer' ? 1 : 'any')" @change="numberChanged" />
    <textarea v-else-if="field.type === 'multiline' || field.type === 'textarea'" :id="id" rows="3"
      :value="String(value ?? '')" @input="emit('change', input($event).value)" />
    <div v-else-if="field.type === 'file'" class="inline">
      <input :id="id" :value="String(value ?? '')" @input="emit('change', input($event).value)" />
      <button type="button" @click="pick">{{ t('fields.choose') }}</button>
    </div>
    <input v-else-if="field.type === 'null'" :id="id" value="null" readonly />
    <input v-else-if="field.type === 'text' || field.type === 'string'" :id="id" :value="String(value ?? '')"
      @input="emit('change', input($event).value)" />
    <template v-else>
      <textarea :id="id" rows="4" :value="invalid ?? JSON.stringify(value, null, 2)"
        :aria-invalid="invalid !== undefined" @change="jsonChanged" />
      <p v-if="invalid !== undefined" role="alert">{{ t('fields.invalidJson') }}</p>
    </template>
  </div>
</template>
