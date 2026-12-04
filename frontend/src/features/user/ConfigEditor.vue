<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { UndoOutlined } from '@ant-design/icons-vue'
import { NoData, SectionCard } from '@auto-mas/ui'
import type { PluginPanelContext } from '@auto-mas/host'
import { translateEditorLabel } from '../../shared/editorLabels'
import {
  isPlainJsonObject,
  readJsonPath,
  type ConfigField,
  type JsonValue,
} from '../../shared/configTypes'
import ConfigFields from './ConfigFields.vue'
import type { ConfigBatch, EditorDetail, EditorFile, EditorFileData } from './editorTypes'

const props = defineProps<{
  panel: PluginPanelContext
  disabled: boolean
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

const t = (key: string, params?: Record<string, string | number>) => translateEditorLabel(props.panel, key, params)
const activeFilename = ref('')
const groupNames: Record<string, string> = {
  常规: 'general',
  任务配置: 'tasks',
  触发配置: 'trigger',
  全局配置: 'global',
  插件配置: 'plugins',
}
/** 左侧导航按分组聚合，保持后端给出的分组顺序与文件顺序。 */
const groups = computed(() => {
  const grouped = new Map<string, EditorFile[]>()
  for (const file of props.detail.files) {
    const name = file.group ?? ''
    grouped.set(name, [...(grouped.get(name) ?? []), file])
  }
  return [...grouped].map(([name, items]) => ({ name, files: items }))
})
const allFiles = computed(() => groups.value.flatMap(group => group.files))
const active = computed(
  () => allFiles.value.find(file => file.filename === activeFilename.value) ?? allFiles.value[0]
)
const readOnly = computed(() => active.value?.editable === false || Boolean(active.value?.parseError))
const fieldsDisabled = computed(() => props.disabled || readOnly.value)

watch(
  allFiles,
  files => {
    if (!files.some(file => file.filename === activeFilename.value)) {
      activeFilename.value = files[0]?.filename ?? ''
    }
  },
  { immediate: true }
)

function groupLabel(name: string) {
  return name && groupNames[name] ? t('fields.group.' + groupNames[name]) : name
}

function value(path: string[], fallback?: JsonValue) {
  const file = active.value
  if (!file) return fallback
  const changed = readJsonPath(props.changes[file.filename], path)
  if (changed !== undefined) return changed
  // 计划页以 baseData（继承值）为显示基准，账号页以 currentData（当前生效值）为准。
  const base = props.plan ? file.baseData : file.currentData
  // The schema can normalize legacy values (notably Routine Items).
  const inherited = readJsonPath(base, path)
  return inherited === undefined ? fallback : inherited
}

function isOverridden(path: string[]) {
  return readJsonPath(props.changes[active.value?.filename ?? ''], path) !== undefined
}

function activeFilenameValue() {
  return active.value?.filename ?? ''
}

function unlistedPaths(
  patch: EditorFileData,
  fields: ConfigField[],
  parent: string[] = []
): string[][] {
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

    <a-row :gutter="24" class="oknte-editor-layout">
      <a-col :xs="24" :md="8" class="oknte-editor-nav">
        <div v-if="groups.length" class="oknte-config-groups" role="navigation" :aria-label="t('fields.files')">
          <div v-for="group in groups" :key="group.name" class="oknte-config-group">
            <div v-if="groupLabel(group.name)" class="oknte-config-group-title">
              {{ groupLabel(group.name) }}
            </div>
            <button
              v-for="file in group.files"
              :key="file.filename"
              type="button"
              class="oknte-config-item"
              :class="{ 'oknte-config-item--active': file.filename === active?.filename }"
              :aria-pressed="file.filename === active?.filename"
              @click="activeFilename = file.filename"
            >
              <span class="oknte-config-item-name">{{ file.displayName }}</span>
              <span v-if="file.taskIndex" class="oknte-config-item-badge">
                -t {{ file.taskIndex }}
              </span>
            </button>
          </div>
        </div>
        <NoData v-else :description="t('fields.noFiles')" />
      </a-col>

      <a-col :xs="24" :md="16" class="oknte-editor-form">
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
            <a-alert v-if="active.parseError" type="error" show-icon :message="t('fields.corrupt')" />
            <a-alert v-else-if="readOnly" type="info" show-icon :message="t('fields.readOnly')" />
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
                @change="(path, nextValue) => emit('change', activeFilenameValue(), path, nextValue)"
                @inherit="path => emit('inherit', activeFilenameValue(), path)"
                @invalid="(path, text) => emit('invalid', activeFilenameValue(), path, text)"
              />

              <div v-if="unlisted.length" class="oknte-stack">
                <a-alert type="warning" show-icon :message="t('plan.unlisted')" />
                <a-space wrap>
                  <a-button
                    v-for="path in unlisted"
                    :key="JSON.stringify(path)"
                    size="small"
                    :disabled="fieldsDisabled"
                    @click="emit('inherit', activeFilenameValue(), path)"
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
      </a-col>
    </a-row>
  </div>
</template>

<style scoped>
.oknte-editor-layout {
  min-height: 320px;
}

.oknte-editor-nav {
  border-right: 1px solid var(--ant-color-border-secondary);
}

.oknte-config-groups {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.oknte-config-group-title {
  padding: 4px 12px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.4px;
  text-transform: uppercase;
  color: var(--ant-color-text-secondary);
}

.oknte-config-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 10px 12px;
  border: 0;
  border-left: 3px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--ant-color-text);
  font-size: 14px;
  text-align: start;
  cursor: pointer;
}

.oknte-config-item:hover {
  background: var(--ant-color-primary-bg-hover);
}

.oknte-config-item--active {
  border-left-color: var(--ant-color-primary);
  background: var(--ant-color-primary-bg);
  font-weight: 600;
}

.oknte-config-item-name {
  min-width: 0;
  overflow-wrap: anywhere;
}

.oknte-config-item-badge {
  flex: 0 0 auto;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--ant-color-fill-secondary);
  color: var(--ant-color-text-secondary);
  font-size: 11px;
  font-weight: 500;
}

.oknte-editor-form {
  min-width: 0;
}

@media (max-width: 768px) {
  .oknte-editor-nav {
    border-right: 0;
    border-bottom: 1px solid var(--ant-color-border-secondary);
    padding-bottom: 12px;
    margin-bottom: 12px;
  }
}
</style>
