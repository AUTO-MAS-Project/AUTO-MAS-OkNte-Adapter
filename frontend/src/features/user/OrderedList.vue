<script setup lang="ts">
import { selectPopupProps } from '../../shared/selectProps'
import { computed, ref } from 'vue'
import {
  ArrowDownOutlined,
  ArrowUpOutlined,
  DeleteOutlined,
  PlusOutlined,
} from '@ant-design/icons-vue'
import type { translateEditorLabel } from '../../shared/editorLabels'
import type { JsonValue } from '../../shared/configTypes'

const props = withDefaults(
  defineProps<{
    value?: JsonValue
    options?: JsonValue[] | null
    allowDuplication?: boolean
    label: (value: JsonValue) => string
    t: (key: string, params?: Parameters<typeof translateEditorLabel>[2]) => string
    disabled?: boolean
  }>(),
  { disabled: false }
)
const emit = defineEmits<{ change: [value: JsonValue] }>()

const items = computed(() => (Array.isArray(props.value) ? props.value : []))
const entryType = computed(() => {
  if (items.value.length && items.value.every(item => typeof item === 'number')) return 'number'
  if (items.value.length && items.value.every(item => typeof item === 'boolean')) return 'boolean'
  return 'text'
})
const newEntry = ref('')
const error = ref('')
const serialize = (value: JsonValue) => JSON.stringify(value)
const options = computed(() => props.options ?? [])
const canAdd = computed(
  () =>
    newEntry.value.trim() !== '' &&
    (entryType.value !== 'number' ||
      options.value.length > 0 ||
      Number.isFinite(Number(newEntry.value)))
)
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

function updateText(event: Event, index: number) {
  const inputEl = event.target as HTMLInputElement
  if (!update(inputEl.value, index)) {
    inputEl.value = String(items.value[index])
  }
}

function updateNumber(val: number | string | null, index: number) {
  if (typeof val !== 'number' || !Number.isFinite(val)) return
  update(val, index)
}

function add() {
  if (!canAdd.value) return
  const value: JsonValue =
    options.value.length || entryType.value === 'boolean'
      ? (JSON.parse(newEntry.value) as JsonValue)
      : entryType.value === 'number'
        ? Number(newEntry.value)
        : newEntry.value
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
  <div class="oknte-stack">
    <div v-if="items.length" class="oknte-ordered-list">
      <div v-for="(item, index) in items" :key="index" class="oknte-ordered-row">
        <span class="oknte-list-index">{{ index + 1 }}</span>

        <a-select
          v-bind="selectPopupProps"
          v-if="options.length"
          :value="serialize(item)"
          :disabled="disabled"
          :aria-label="t('fields.entry', { number: index + 1 })"
          class="oknte-list-control"
          @change="(val: unknown) => update(JSON.parse(String(val)) as JsonValue, index)"
        >
          <a-select-option
            v-if="!options.some(option => serialize(option) === serialize(item))"
            :value="serialize(item)"
          >
            {{ label(item) }}
          </a-select-option>
          <a-select-option
            v-for="option in options"
            :key="serialize(option)"
            :value="serialize(option)"
            :disabled="allowDuplication === false && contains(option, index)"
          >
            {{ label(option) }}
          </a-select-option>
        </a-select>

        <div v-else-if="entryType === 'boolean'" class="oknte-list-control">
          <a-switch
            :checked="item === true"
            :disabled="disabled"
            :aria-label="t('fields.entry', { number: index + 1 })"
            @change="(checked: boolean | string | number) => update(Boolean(checked), index)"
          />
        </div>

        <a-input-number
          v-else-if="entryType === 'number'"
          :value="typeof item === 'number' ? item : null"
          :disabled="disabled"
          :aria-label="t('fields.entry', { number: index + 1 })"
          class="oknte-list-control"
          @change="(val: number | string | null) => updateNumber(val, index)"
        />

        <a-input
          v-else
          :value="String(item)"
          :disabled="disabled"
          :aria-label="t('fields.entry', { number: index + 1 })"
          class="oknte-list-control"
          @blur="updateText($event, index)"
          @press-enter="updateText($event, index)"
        />

        <a-space :size="4">
          <a-button
            size="small"
            :disabled="disabled || index === 0"
            :title="t('fields.up')"
            :aria-label="t('fields.up')"
            @click="reorder(index, index - 1)"
          >
            <template #icon><ArrowUpOutlined /></template>
          </a-button>
          <a-button
            size="small"
            :disabled="disabled || index === items.length - 1"
            :title="t('fields.down')"
            :aria-label="t('fields.down')"
            @click="reorder(index, index + 1)"
          >
            <template #icon><ArrowDownOutlined /></template>
          </a-button>
          <a-button
            size="small"
            danger
            :disabled="disabled"
            :title="t('fields.remove')"
            :aria-label="t('fields.remove')"
            @click="reorder(index)"
          >
            <template #icon><DeleteOutlined /></template>
          </a-button>
        </a-space>
      </div>
    </div>

    <div class="oknte-ordered-add">
      <span class="oknte-list-index oknte-list-index--add" aria-hidden="true">+</span>
      <a-select
        v-bind="selectPopupProps"
        v-if="options.length || entryType === 'boolean'"
        :value="newEntry || undefined"
        :placeholder="t('fields.choose')"
        :disabled="disabled"
        :aria-label="t('fields.newEntry')"
        class="oknte-list-control"
        @change="(val: unknown) => { newEntry = String(val ?? '') }"
      >
        <a-select-option
          v-for="option in options.length ? options : [true, false]"
          :key="serialize(option)"
          :value="serialize(option)"
          :disabled="allowDuplication === false && contains(option)"
        >
          {{ label(option) }}
        </a-select-option>
      </a-select>

      <a-input-number
        v-else-if="entryType === 'number'"
        :value="newEntry === '' ? null : Number(newEntry)"
        :placeholder="t('fields.newEntry')"
        :disabled="disabled"
        :aria-label="t('fields.newEntry')"
        class="oknte-list-control"
        @update:value="
          (val: number | string | null) => {
            newEntry = val === null || val === undefined ? '' : String(val)
          }
        "
        @press-enter="add"
      />

      <a-input
        v-else
        v-model:value="newEntry"
        :placeholder="t('fields.newEntry')"
        :disabled="disabled"
        :aria-label="t('fields.newEntry')"
        class="oknte-list-control"
        @press-enter="add"
      />

      <a-button :disabled="disabled || !canAdd" @click="add">
        <template #icon><PlusOutlined /></template>
        {{ t('fields.add') }}
      </a-button>
    </div>

    <a-alert v-if="error" type="error" show-icon :message="error" />
  </div>
</template>
