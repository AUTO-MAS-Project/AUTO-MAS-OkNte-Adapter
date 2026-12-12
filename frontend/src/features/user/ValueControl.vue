<script setup lang="ts">
import { selectPopupProps } from '../../shared/selectProps'
import { computed, inject, ref, watch } from 'vue'
import { FileOutlined, FolderOpenOutlined } from '@ant-design/icons-vue'
import { FieldLabelWithHint } from '@auto-mas/ui'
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
    commitOnBlur?: boolean
    hideLabel?: boolean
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
const isInteger = computed(() => props.field.type === 'int' || props.field.type === 'integer')
const numeric = computed(() => isInteger.value || ['number', 'float'].includes(props.field.type))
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
const editingJson = ref(false)
const textDraft = ref('')
const editingText = ref(false)
const numberDraft = ref<number | string | null>(null)
const editingNumber = ref(false)
watch(
  [() => props.invalid, () => props.value],
  ([invalidText, val]) => {
    if (!editingText.value) textDraft.value = String(val ?? '')
    if (!editingNumber.value) numberDraft.value = typeof val === 'number' ? val : null
    if (!editingJson.value) {
      jsonDraft.value = invalidText ?? (val === undefined ? '' : JSON.stringify(val, null, 2))
    }
  },
  { immediate: true }
)

function numberChanged(val: number | string | null) {
  const num =
    typeof val === 'number' ? val : typeof val === 'string' && val.trim() ? Number(val) : NaN
  if (!Number.isFinite(num)) return false
  if (props.field.min !== null && num < props.field.min) return false
  if (props.field.max !== null && num > props.field.max) return false
  if (isInteger.value && !Number.isInteger(num)) return false
  if (num !== props.value) emit('change', num)
  return true
}

function stageNumber(value: number | string | null) {
  numberDraft.value = value
  if (!props.commitOnBlur) numberChanged(value)
}

function commitNumber() {
  if (props.commitOnBlur) return numberChanged(numberDraft.value)
  return true
}

function blurNumber() {
  editingNumber.value = false
  if (!commitNumber()) {
    numberDraft.value = typeof props.value === 'number' ? props.value : null
  }
}

function stageText(val: string) {
  textDraft.value = val
  if (!props.commitOnBlur) emit('change', val)
}

function commitText() {
  if (props.commitOnBlur && textDraft.value !== String(props.value ?? '')) {
    emit('change', textDraft.value)
  }
}

function blurText() {
  editingText.value = false
  commitText()
}

function onFileInputChange(event: Event) {
  if (props.commitOnBlur && event.type === 'click') {
    textDraft.value = ''
    commitText()
  }
}

function commitJson(text: string, apply: boolean) {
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
    if (apply) {
      if (JSON.stringify(parsed) !== JSON.stringify(props.value)) emit('change', parsed)
      emit('invalid')
    }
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
    const result = await props.panel.pickPath({
      mode: spec?.selectorType ?? 'file',
      defaultPath: textDraft.value || String(props.value ?? '') || undefined,
      filters: filters?.length ? filters : undefined,
    })
    if (result.path) {
      textDraft.value = result.path
      emit('change', result.path)
    }
  })
}
</script>

<template>
  <a-form-item
    :validate-status="invalid !== undefined ? 'error' : undefined"
    :help="invalid !== undefined ? t('fields.invalidJson') : undefined"
    :style="{ marginBottom: 0 }"
  >
    <template v-if="!hideLabel" #label>
      <FieldLabelWithHint :text="field.label || field.name" :hint="field.description || undefined" variant="form" />
    </template>

    <a-switch
      v-if="['boolean', 'bool'].includes(field.type)"
      :checked="value === true"
      :aria-label="field.label || field.name"
      :disabled="disabled"
      @change="(checked: boolean) => emit('change', checked)"
    />

    <RoutineItems
      v-else-if="field.type === 'routine_items'"
      :field="field"
      :value="value"
      :labels="labels"
      :t="t"
      :disabled="disabled"
      @change="emit('change', $event)"
    />

    <a-select
      v-bind="selectPopupProps"
      v-else-if="multiple"
      mode="multiple"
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
      v-bind="selectPopupProps"
      v-else-if="field.type === 'select'"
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
      :value="numberDraft"
      :min="field.min ?? undefined"
      :max="field.max ?? undefined"
      :step="field.step ?? (isInteger ? 1 : 0.1)"
      :precision="isInteger ? 0 : undefined"
      :disabled="disabled"
      style="width: 100%"
      @focus="editingNumber = true"
      @change="stageNumber"
      @blur="blurNumber"
      @press-enter="commitNumber"
    />

    <a-textarea
      v-else-if="field.type === 'multiline' || field.type === 'textarea'"
      :rows="3"
      :value="textDraft"
      :disabled="disabled"
      @focus="editingText = true"
      @update:value="stageText"
      @blur="blurText"
    />

    <a-space-compact v-else-if="field.type === 'file'" block>
      <a-input
        allow-clear
        :value="textDraft"
        :placeholder="t('fields.choose')"
        :disabled="disabled"
        @focus="editingText = true"
        @update:value="stageText"
        @change="onFileInputChange"
        @blur="blurText"
        @press-enter="commitText"
      />
      <a-button :disabled="disabled" @click="pick">
        <template #icon>
          <FolderOpenOutlined v-if="field.fileSelector?.selectorType === 'folder'" />
          <FileOutlined v-else />
        </template>
        {{ t('fields.choose') }}
      </a-button>
    </a-space-compact>

    <a-input v-else-if="field.type === 'null'" value="null" readonly :disabled="disabled" />

    <a-input
      v-else-if="field.type === 'text' || field.type === 'string'"
      :value="textDraft"
      :disabled="disabled"
      @focus="editingText = true"
      @update:value="stageText"
      @blur="blurText"
      @press-enter="commitText"
    />

    <a-textarea
      v-else
      v-model:value="jsonDraft"
      :rows="4"
      :disabled="disabled"
      :status="invalid !== undefined ? 'error' : undefined"
      class="oknte-json-textarea"
      @focus="editingJson = true"
      @update:value="(text: string) => commitJson(text, !commitOnBlur)"
      @blur="editingJson = false; commitJson(jsonDraft, true)"
    />
  </a-form-item>
</template>
