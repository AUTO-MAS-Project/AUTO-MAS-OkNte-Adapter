<script setup lang="ts">
import { computed, ref } from 'vue'
import { input, selection, type Panel } from './bridge'
import type { JsonValue } from './configTypes'

const props = defineProps<{
  value?: JsonValue
  options?: JsonValue[] | null
  allowDuplication?: boolean
  label: (value: JsonValue) => string
  t: Panel['t']
}>()
const emit = defineEmits<{ change: [value: JsonValue] }>()
const items = computed(() => Array.isArray(props.value) ? props.value : [])
const entryType = computed(() => {
  if (items.value.length && items.value.every(item => typeof item === 'number')) return 'number'
  if (items.value.length && items.value.every(item => typeof item === 'boolean')) return 'boolean'
  return 'text'
})
const newEntry = ref('')
const error = ref('')
const serialize = (value: JsonValue) => JSON.stringify(value)
const options = computed(() => props.options ?? [])
const canAdd = computed(() => newEntry.value.trim() !== '' &&
  (entryType.value !== 'number' || options.value.length || Number.isFinite(Number(newEntry.value))))
const contains = (value: JsonValue, except = -1) =>
  items.value.some((item, index) => index !== except && serialize(item) === serialize(value))

function update(value: JsonValue, index = -1) {
  if (props.allowDuplication === false && contains(value, index)) {
    error.value = props.t('fields.duplicate')
    return false
  }
  const next = [...items.value]
  if (index < 0) next.push(value)
  else next[index] = value
  emit('change', next)
  error.value = ''
  return true
}

function changeInput(event: Event, index: number) {
  const field = input(event)
  const value = entryType.value === 'number' ? field.valueAsNumber : field.value
  if ((typeof value === 'number' && !Number.isFinite(value)) || !update(value, index)) {
    field.value = String(items.value[index])
  }
}

function add() {
  if (!canAdd.value) return
  const value = options.value.length || entryType.value === 'boolean'
    ? JSON.parse(newEntry.value)
    : entryType.value === 'number' ? Number(newEntry.value) : newEntry.value
  if (update(value)) newEntry.value = ''
}

function reorder(index: number, destination?: number) {
  const next = [...items.value]
  const [item] = next.splice(index, 1)
  if (destination !== undefined) next.splice(destination, 0, item)
  emit('change', next)
  error.value = ''
}
</script>

<template>
  <div class="stack">
    <ol v-if="items.length" class="list">
      <li v-for="(item, index) in items" :key="index">
        <div class="inline">
          <select v-if="options.length" :value="serialize(item)" :aria-label="t('fields.entry', { number: index + 1 })"
            @change="update(JSON.parse(selection($event).value), index)">
            <option v-if="!options.some(option => serialize(option) === serialize(item))" :value="serialize(item)">
              {{ label(item) }}
            </option>
            <option v-for="option in options" :key="serialize(option)" :value="serialize(option)"
              :disabled="allowDuplication === false && contains(option, index)">{{ label(option) }}</option>
          </select>
          <input v-else-if="entryType === 'boolean'" type="checkbox" :checked="item === true"
            :aria-label="t('fields.entry', { number: index + 1 })"
            @change="input($event).checked = update(input($event).checked, index) ? input($event).checked : item === true" />
          <input v-else :type="entryType" step="any" :value="String(item)"
            :aria-label="t('fields.entry', { number: index + 1 })" @change="changeInput($event, index)" />
          <button type="button" :disabled="index === 0" @click="reorder(index, index - 1)">{{ t('fields.up') }}</button>
          <button type="button" :disabled="index === items.length - 1" @click="reorder(index, index + 1)">{{ t('fields.down') }}</button>
          <button type="button" @click="reorder(index)">{{ t('fields.remove') }}</button>
        </div>
      </li>
    </ol>
    <div class="inline">
      <select v-if="options.length || entryType === 'boolean'" v-model="newEntry" :aria-label="t('fields.newEntry')">
        <option value="" disabled>{{ t('fields.choose') }}</option>
        <option v-for="option in options.length ? options : [true, false]" :key="serialize(option)" :value="serialize(option)"
          :disabled="allowDuplication === false && contains(option)">{{ label(option) }}</option>
      </select>
      <input v-else :value="newEntry" :type="entryType" step="any"
        :aria-label="t('fields.newEntry')" @input="newEntry = input($event).value" />
      <button type="button" :disabled="!canAdd" @click="add">{{ t('fields.add') }}</button>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
  </div>
</template>
