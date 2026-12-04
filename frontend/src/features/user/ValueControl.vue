<script setup lang="ts">
import { computed, inject, ref, watch } from 'vue'
import { FolderOpenOutlined } from '@ant-design/icons-vue'
import { SwitchTile } from '@auto-mas/ui'
import type { PluginPanelContext } from '@auto-mas/host'
import { operationFeedbackKey } from '../../shared/operationFeedback'
import { translateEditorLabel } from '../../shared/editorLabels'
import type { ConfigField, JsonValue } from '../../shared/configTypes'
import OrderedList from './OrderedList.vue'
import RoutineItems from './RoutineItems.vue'

const props = withDefaults(
  defineProps<{
    field: ConfigField
    value?: JsonValue
    invalid?: string
    panel: PluginPanelContext
    labels: Record<string, string>
    disabled?: boolean
  }>(),
  { disabled: false }
)
const emit = defineEmits<{ change: [value: JsonValue]; invalid: [text?: string] }>()

const t = (key: string, params?: Record<string, string | number>) => translateEditorLabel(props.panel, key, params)
const feedback = inject(operationFeedbackKey)
if (!feedback) throw new Error('Missing OkNte operation feedback')
const { run } = feedback
const list = computed(() => props.field.type === 'list' || props.field.type === 'string_list')
const multiple = computed(
  () =>
    props.field.type === 'multi_select' ||
    (list.value &&
      props.field.listMode === 'multiple' &&
      props.field.allowDuplication !== true &&
      Boolean(props.field.options?.length))
)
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
const selected = computed(() =>
  Array.isArray(props.value) ? props.value.map(item => JSON.stringify(item)) : []
)
const label = (value: JsonValue) =>
  props.labels[String(value)] ?? (value === null ? 'null' : String(value))

const jsonDraft = ref('')
watch(
  [() => props.invalid, () => props.value],
  ([invalidText, val]) => {
    jsonDraft.value = invalidText ?? (val === undefined ? '' : JSON.stringify(val, null, 2))
  },
  { immediate: true }
)

function numberChanged(val: number | string | null) {
  if (typeof val !== 'number' || !Number.isFinite(val)) return
  if (props.field.min !== null && val < props.field.min) return
  if (props.field.max !== null && val > props.field.max) return
  if (props.field.type === 'integer' && !Number.isInteger(val)) return
  emit('change', val)
}

function commitJson() {
  const text = jsonDraft.value
  try {
    const parsed = JSON.parse(text) as JsonValue
    if (list.value && !Array.isArray(parsed)) throw new TypeError('Expected an array')
    if (
      Array.isArray(parsed) &&
      props.field.allowDuplication === false &&
      new Set(parsed.map(item => JSON.stringify(item))).size !== parsed.length
    ) {
      throw new TypeError('Expected unique list entries')
    }
    emit('change', parsed)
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
    const extensions = match[2]
      .trim()
      .split(/\s+/)
      .map(pattern => (pattern === '*.*' ? '*' : pattern.replace(/^\*?\./, '')))
    return [{ name: match[1].trim() || group, extensions }]
  })
  await run(async () => {
    const { path } = await props.panel.pickPath({
      mode: spec?.selectorType ?? 'file',
      defaultPath: String(props.value ?? '') || undefined,
      filters: filters?.length ? filters : undefined,
    })
    if (path) emit('change', path)
  })
}
</script>

<template>
  <SwitchTile
    v-if="field.type === 'boolean'"
    :title="field.label || field.name"
    :description="field.description || undefined"
    :checked="value === true"
    :disabled="disabled"
    @change="(checked: boolean) => emit('change', checked)"
  />

  <a-form-item
    v-else
    :validate-status="invalid !== undefined ? 'error' : undefined"
    :help="invalid !== undefined ? t('fields.invalidJson') : undefined"
    :extra="field.description || undefined"
  >
    <template #label>
      <span class="oknte-form-label">{{ field.label || field.name }}</span>
    </template>

    <RoutineItems
      v-if="field.type === 'routine_items'"
      :field="field"
      :value="value"
      :labels="labels"
      :t="t"
      :disabled="disabled"
      @change="emit('change', $event)"
    />

    <a-select
      v-else-if="multiple"
      mode="multiple"
      size="large"
      :value="selected"
      :disabled="disabled"
      style="width: 100%"
      @change="
        (vals: unknown) =>
          emit(
            'change',
            (Array.isArray(vals) ? vals : []).map(item => JSON.parse(String(item)) as JsonValue)
          )
      "
    >
      <a-select-option v-for="[key, option] in rawOptions" :key="key" :value="key">
        {{ label(option) }}
      </a-select-option>
    </a-select>

    <OrderedList
      v-else-if="list && !complexList"
      :value="value"
      :options="field.options"
      :label="label"
      :allow-duplication="field.allowDuplication"
      :t="t"
      :disabled="disabled"
      @change="emit('change', $event)"
    />

    <a-select
      v-else-if="field.type === 'select'"
      size="large"
      :value="value !== undefined ? JSON.stringify(value) : undefined"
      :placeholder="t('fields.choose')"
      :disabled="disabled"
      style="width: 100%"
      @change="(val: unknown) => emit('change', JSON.parse(String(val)) as JsonValue)"
    >
      <a-select-option v-for="[key, option] in rawOptions" :key="key" :value="key">
        {{ label(option) }}
      </a-select-option>
    </a-select>

    <a-input-number
      v-else-if="numeric"
      size="large"
      :value="typeof value === 'number' ? value : null"
      :min="field.min ?? undefined"
      :max="field.max ?? undefined"
      :step="field.step ?? (field.type === 'integer' ? 1 : 0.1)"
      :precision="field.type === 'integer' ? 0 : undefined"
      :disabled="disabled"
      style="width: 100%"
      @change="numberChanged"
    />

    <a-textarea
      v-else-if="field.type === 'multiline' || field.type === 'textarea'"
      :rows="3"
      :value="String(value ?? '')"
      :disabled="disabled"
      @update:value="(val: string) => emit('change', val)"
    />

    <a-input-group v-else-if="field.type === 'file'" compact class="oknte-path-group">
      <a-input
        size="large"
        :value="String(value ?? '')"
        :disabled="disabled"
        @update:value="(val: string) => emit('change', val)"
      />
      <a-button size="large" class="oknte-path-btn" :disabled="disabled" @click="pick">
        <template #icon><FolderOpenOutlined /></template>
        {{ t('fields.choose') }}
      </a-button>
    </a-input-group>

    <a-input v-else-if="field.type === 'null'" size="large" value="null" readonly :disabled="disabled" />

    <a-input
      v-else-if="field.type === 'text' || field.type === 'string'"
      size="large"
      :value="String(value ?? '')"
      :disabled="disabled"
      @update:value="(val: string) => emit('change', val)"
    />

    <a-textarea
      v-else
      v-model:value="jsonDraft"
      :rows="4"
      :disabled="disabled"
      :status="invalid !== undefined ? 'error' : undefined"
      class="oknte-json-textarea"
      @blur="commitJson"
    />
  </a-form-item>
</template>
