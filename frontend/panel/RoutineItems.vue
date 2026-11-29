<script setup lang="ts">
import { computed } from 'vue'
import { input, type Panel } from './bridge'
import { isPlainJsonObject, type ConfigField, type JsonValue, type RoutineItemValue } from './configTypes'

const props = defineProps<{
  field: ConfigField
  value?: JsonValue
  labels: Record<string, string>
  t: Panel['t']
}>()
const emit = defineEmits<{ change: [value: JsonValue] }>()
const definitions = computed(() => new Map(props.field.itemDefinitions?.map(item => [item.id, item])))
const items = computed(() => {
  const current: RoutineItemValue[] = Array.isArray(props.value) ? props.value.flatMap(item =>
    isPlainJsonObject(item) && typeof item.id === 'string'
      ? [{ ...item, id: item.id, enabled: item.enabled === true }]
      : [],
  ) : []
  const known = new Set(current.map(item => item.id))
  for (const item of definitions.value.values()) {
    if (!known.has(item.id)) current.push({ id: item.id, enabled: Boolean(item.defaultEnabled) })
  }
  const groups = new Set<string>()
  return current.map(item => {
    const group = definitions.value.get(item.id)?.exclusiveGroup
    if (!group || !item.enabled) return item
    if (groups.has(group)) return { ...item, enabled: false }
    groups.add(group)
    return item
  })
})

function toggle(index: number, enabled: boolean) {
  const group = definitions.value.get(items.value[index].id)?.exclusiveGroup
  emit('change', items.value.map((item, i) => {
    if (i === index) return { ...item, enabled }
    if (enabled && group && definitions.value.get(item.id)?.exclusiveGroup === group) {
      return { ...item, enabled: false }
    }
    return item
  }))
}

function move(index: number, offset: number) {
  const next = [...items.value]
  const [item] = next.splice(index, 1)
  next.splice(index + offset, 0, item)
  emit('change', next)
}
</script>

<template>
  <ol v-if="items.length" class="list">
    <li v-for="(item, index) in items" :key="index">
      <div class="inline">
        <label class="inline">
          <input type="checkbox" :checked="item.enabled" @change="toggle(index, input($event).checked)" />
          {{ definitions.get(item.id)?.label || labels[item.id] || item.id }}
        </label>
        <button type="button" :disabled="index === 0" @click="move(index, -1)">{{ t('fields.up') }}</button>
        <button type="button" :disabled="index === items.length - 1" @click="move(index, 1)">{{ t('fields.down') }}</button>
      </div>
    </li>
  </ol>
  <p v-else class="field-hint">{{ t('fields.empty') }}</p>
</template>
