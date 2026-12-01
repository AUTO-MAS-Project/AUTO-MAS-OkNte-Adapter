<script setup lang="ts">
import { computed, ref } from 'vue'
import { UndoOutlined } from '@ant-design/icons-vue'
import { NoData, SectionCard } from '@auto-mas/ui'
import type { Panel } from './bridge'
import {
  isPlainJsonObject,
  readJsonPath,
  type ConfigField,
  type ConfigFile,
  type JsonValue,
} from './configTypes'
import ConfigFields from './ConfigFields.vue'

type Data = Record<string, JsonValue>
export type ConfigBatch = Record<string, Data>
export type EditorFile = ConfigFile & { baseData?: Data; overrides?: Data }
export type EditorDetail = {
  files: EditorFile[]
  optionLabels: Record<string, string>
  warnings: string[]
}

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
const groupNames: Record<string, string> = {
  常规: 'general',
  日常: 'daily',
  异象: 'anomaly',
  插件配置: 'plugins',
}
const groups = computed(() => [...new Set(props.detail.files.map(file => file.group))])
const group = computed(() =>
  groups.value.includes(activeGroup.value) ? activeGroup.value : groups.value[0]
)
const files = computed(() => props.detail.files.filter(file => file.group === group.value))
const active = computed(
  () => files.value.find(file => file.filename === activeFilename.value) ?? files.value[0]
)
const readOnly = computed(() => active.value?.editable === false || Boolean(active.value?.parseError))
const fieldsDisabled = computed(() => props.panel.disabled.value || readOnly.value)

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
  <div class="oknte-stack">
    <a-alert
      v-if="detail.warnings.length"
      type="warning"
      show-icon
      :message="t('fields.discoveryWarnings')"
    >
      <template #description>
        <ul class="oknte-alert-list">
          <li v-for="(warning, index) in detail.warnings" :key="index">{{ warning }}</li>
        </ul>
      </template>
    </a-alert>

    <a-tabs
      v-if="groups.length"
      :active-key="group"
      size="small"
      class="oknte-group-tabs"
      @change="(key: string | number) => { activeGroup = String(key) }"
    >
      <a-tab-pane
        v-for="item in groups"
        :key="item"
        :tab="groupNames[item] ? t('fields.group.' + groupNames[item]) : item"
      />
    </a-tabs>

    <div v-if="files.length" class="oknte-file-nav" role="navigation" :aria-label="t('fields.files')">
      <a-button
        v-for="file in files"
        :key="file.filename"
        :type="file.filename === active?.filename ? 'primary' : 'default'"
        :aria-pressed="file.filename === active?.filename"
        @click="activeFilename = file.filename"
      >
        {{ file.displayName }}
      </a-button>
    </div>

    <SectionCard
      v-if="active"
      variant="sub"
      :title="active.displayName"
      :subtitle="active.filename"
    >
      <template v-if="active.source?.pluginName || active.source?.pluginId" #actions>
        <a-tag>
          {{
            t('fields.source', {
              plugin: active.source.pluginName || active.source.pluginId || '',
            })
          }}
          {{ active.source.pluginVersion || '' }}
        </a-tag>
      </template>

      <div class="oknte-stack">
        <a-alert
          v-if="active.source?.status === 'restricted'"
          type="warning"
          show-icon
          :message="t('fields.restricted')"
        />
        <a-alert
          v-if="active.source?.metadataSource === 'json'"
          type="info"
          show-icon
          :message="t('fields.inferred')"
        />
        <a-alert
          v-if="active.parseError"
          type="error"
          show-icon
          :message="t('fields.corrupt')"
        />
        <a-alert
          v-else-if="readOnly"
          type="info"
          show-icon
          :message="t('fields.readOnly')"
        />
        <a-alert v-if="active.source?.warnings?.length" type="warning" show-icon>
          <template #message>
            <ul class="oknte-alert-list">
              <li v-for="(warning, index) in active.source.warnings" :key="index">
                {{ warning }}
              </li>
            </ul>
          </template>
        </a-alert>

        <template v-if="!active.parseError">
          <ConfigFields
            :key="active.filename"
            :fields="active.fields"
            :panel="panel"
            :labels="detail.optionLabels"
            :get-value="value"
            :is-overridden="plan ? isOverridden : undefined"
            :invalid="invalid[active.filename] ?? {}"
            :disabled="fieldsDisabled"
            @change="(path, nextValue) => emit('change', active!.filename, path, nextValue)"
            @inherit="path => emit('inherit', active!.filename, path)"
            @invalid="(path, text) => emit('invalid', active!.filename, path, text)"
          />

          <div v-if="unlisted.length" class="oknte-stack">
            <a-alert type="warning" show-icon :message="t('plan.unlisted')" />
            <a-space wrap>
              <a-button
                v-for="path in unlisted"
                :key="JSON.stringify(path)"
                size="small"
                :disabled="fieldsDisabled"
                @click="emit('inherit', active.filename, path)"
              >
                <template #icon><UndoOutlined /></template>
                {{ t('plan.inheritField', { field: path.join(' / ') }) }}
              </a-button>
            </a-space>
          </div>
        </template>
      </div>
    </SectionCard>

    <NoData v-else :description="t('fields.noFiles')" />
  </div>
</template>
