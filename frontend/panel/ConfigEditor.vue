<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Panel } from './bridge'
import {
  isPlainJsonObject,
  readJsonPath,
  type ConfigField, type ConfigFile, type JsonValue,
} from './configTypes'
import ConfigFields from './ConfigFields.vue'

type Data = Record<string, JsonValue>
export type ConfigBatch = Record<string, Data>
export type EditorFile = ConfigFile & { baseData?: Data; overrides?: Data }
export type EditorDetail = { files: EditorFile[]; optionLabels: Record<string, string>; warnings: string[] }

const props = defineProps<{
  panel: Panel
  detail: EditorDetail
  changes: ConfigBatch
  invalid: Record<string, Record<string, string>>
  plan?: boolean
}>()
const emit = defineEmits<{
  change: [file: string, path: string[], value: JsonValue]
  inherit: [file: string, path: string[]]
  invalid: [file: string, path: string[], text?: string]
}>()
const t = props.panel.t
const activeGroup = ref('')
const activeFilename = ref('')
const groupNames: Record<string, string> = { 常规: 'general', 日常: 'daily', 异象: 'anomaly', 插件配置: 'plugins' }
const groups = computed(() => [...new Set(props.detail.files.map(file => file.group))])
const group = computed(() => groups.value.includes(activeGroup.value) ? activeGroup.value : groups.value[0])
const files = computed(() => props.detail.files.filter(file => file.group === group.value))
const active = computed(() => files.value.find(file => file.filename === activeFilename.value) ?? files.value[0])
const readOnly = computed(() => active.value?.editable === false || Boolean(active.value?.parseError))
const configDisabled = props.panel.disabled

function value(path: string[], fallback?: JsonValue) {
  const file = active.value
  if (!file) return fallback
  const changed = readJsonPath(props.changes[file.filename], path)
  if (changed !== undefined) return changed
  const base = props.plan ? file.baseData : file.currentData
  // The schema can normalize legacy values (notably Routine Items).
  const inherited = readJsonPath(base, path)
  return fallback === undefined ? inherited : fallback
}

function isOverridden(path: string[]) {
  return readJsonPath(props.changes[active.value!.filename], path) !== undefined
}

function unlistedPaths(patch: Data, fields: ConfigField[], parent: string[] = []): string[][] {
  return Object.entries(patch).flatMap(([name, change]) => {
    const path = [...parent, name]
    const field = fields.find(item => item.name === name && !item.hidden)
    if (isPlainJsonObject(change) && (field?.children || !field) && Object.keys(change).length) {
      return unlistedPaths(change, field?.children ?? [], path)
    }
    return field ? [] : [path]
  })
}

const unlisted = computed(() => {
  const file = active.value
  return file && props.plan ? unlistedPaths(props.changes[file.filename] ?? {}, file.fields) : []
})
</script>

<template>
  <div class="stack">
    <div v-if="detail.warnings.length" class="notice" role="status">
      <p>{{ t('fields.discoveryWarnings') }}</p>
      <ul class="list"><li v-for="(warning, index) in detail.warnings" :key="index">{{ warning }}</li></ul>
    </div>
    <nav v-if="groups.length" class="panel-nav" :aria-label="t('fields.groups')">
      <button v-for="item in groups" :key="item" type="button" :aria-pressed="item === group"
        @click="activeGroup = item">
        {{ groupNames[item] ? t('fields.group.' + groupNames[item]) : item }}
      </button>
    </nav>
    <nav v-if="files.length" class="panel-nav" :aria-label="t('fields.files')">
      <button v-for="file in files" :key="file.filename" type="button" :aria-pressed="file.filename === active?.filename"
        @click="activeFilename = file.filename">{{ file.displayName }}</button>
    </nav>
    <section v-if="active" class="section stack">
      <h3>{{ active.displayName }}</h3>
      <p class="field-hint">{{ active.filename }}</p>
      <p v-if="active.source?.pluginName || active.source?.pluginId" class="field-hint">
        {{ t('fields.source', { plugin: active.source.pluginName || active.source.pluginId || '' }) }}
        {{ active.source.pluginVersion || '' }}
      </p>
      <p v-if="active.source?.status === 'restricted'" class="notice">{{ t('fields.restricted') }}</p>
      <p v-if="active.source?.metadataSource === 'json'" class="notice">{{ t('fields.inferred') }}</p>
      <p v-if="active.parseError" class="notice" role="alert">{{ t('fields.corrupt') }}</p>
      <p v-else-if="readOnly" class="notice">{{ t('fields.readOnly') }}</p>
      <ul v-if="active.source?.warnings?.length" class="list notice">
        <li v-for="(warning, index) in active.source.warnings" :key="index">{{ warning }}</li>
      </ul>
      <fieldset v-if="!active.parseError" :disabled="configDisabled || readOnly">
        <legend>{{ t('fields.values') }}</legend>
        <ConfigFields :key="active.filename" :fields="active.fields" :panel="panel"
          :labels="detail.optionLabels" :get-value="value" :is-overridden="plan ? isOverridden : undefined"
          :invalid="invalid[active.filename] ?? {}"
          @change="(path, value) => emit('change', active!.filename, path, value)"
          @inherit="path => emit('inherit', active!.filename, path)"
          @invalid="(path, text) => emit('invalid', active!.filename, path, text)" />
        <div v-if="unlisted.length" class="stack">
          <p class="field-hint">{{ t('plan.unlisted') }}</p>
          <div class="actions">
            <button v-for="path in unlisted" :key="JSON.stringify(path)" type="button"
              @click="emit('inherit', active.filename, path)">
              {{ t('plan.inheritField', { field: path.join(' / ') }) }}
            </button>
          </div>
        </div>
      </fieldset>
    </section>
    <p v-else>{{ t('fields.noFiles') }}</p>
  </div>
</template>
