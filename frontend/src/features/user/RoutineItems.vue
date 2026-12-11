<script setup lang="ts">
import { computed } from 'vue'
import { ArrowDownOutlined, ArrowUpOutlined } from '@ant-design/icons-vue'
import { NoData } from '@auto-mas/ui'
import type { translateEditorLabel } from '../../shared/editorLabels'
import {
  isPlainJsonObject,
  type ConfigField,
  type JsonValue,
  type RoutineItemValue,
} from '../../shared/configTypes'

const props = withDefaults(
  defineProps<{
    field: ConfigField
    value?: JsonValue
    labels: Record<string, string>
    t: (key: string, params?: Parameters<typeof translateEditorLabel>[2]) => string
    disabled?: boolean
  }>(),
  { disabled: false }
)
const emit = defineEmits<{ change: [value: JsonValue] }>()

const definitions = computed(
  () => new Map(props.field.itemDefinitions?.map(item => [item.id, item]))
)
const items = computed(() => {
  const current: RoutineItemValue[] = Array.isArray(props.value)
    ? props.value.flatMap(item =>
        isPlainJsonObject(item) && typeof item.id === 'string'
          ? [{ ...item, id: item.id, enabled: item.enabled === true }]
          : []
      )
    : []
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
  emit(
    'change',
    items.value.map((item, i) => {
      if (i === index) return { ...item, enabled }
      if (enabled && group && definitions.value.get(item.id)?.exclusiveGroup === group) {
        return { ...item, enabled: false }
      }
      return item
    })
  )
}

function move(index: number, offset: number) {
  const next = [...items.value]
  const [item] = next.splice(index, 1)
  next.splice(index + offset, 0, item)
  emit('change', next)
}
</script>

<template>
  <div v-if="items.length" class="oknte-routine-list">
    <div v-for="(item, index) in items" :key="item.id" class="oknte-routine-row">
      <a-checkbox
        :checked="item.enabled"
        :disabled="disabled"
        @change="(e: { target: { checked: boolean } }) => toggle(index, e.target.checked)"
      >
        <span class="oknte-routine-label">
          {{ definitions.get(item.id)?.label || labels[item.id] || item.id }}
          <code>{{ item.id }}</code>
        </span>
      </a-checkbox>
      <a-space :size="4">
        <a-button
          size="small"
          :disabled="disabled || index === 0"
          :title="t('fields.up')"
          :aria-label="t('fields.up')"
          @click="move(index, -1)"
        >
          <template #icon><ArrowUpOutlined /></template>
        </a-button>
        <a-button
          size="small"
          :disabled="disabled || index === items.length - 1"
          :title="t('fields.down')"
          :aria-label="t('fields.down')"
          @click="move(index, 1)"
        >
          <template #icon><ArrowDownOutlined /></template>
        </a-button>
      </a-space>
    </div>
  </div>
  <NoData v-else :description="t('fields.empty')" />
</template>
