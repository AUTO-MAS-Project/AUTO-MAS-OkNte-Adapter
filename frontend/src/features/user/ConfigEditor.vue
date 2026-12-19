<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RightOutlined, UndoOutlined } from '@ant-design/icons-vue'
import { NoData } from '@auto-mas/ui'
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
const UNCLASSIFIED_GROUP = '未归类配置'
const activeFilename = ref('')
const unclassifiedExpanded = ref(false)
const groupNames: Record<string, string> = {
  常规: 'general',
  任务配置: 'tasks',
  触发配置: 'trigger',
  全局配置: 'global',
  插件配置: 'plugins',
  [UNCLASSIFIED_GROUP]: 'unclassified',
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

const onlyUnclassifiedGroup = computed(
  () => groups.value.length === 1 && groups.value[0].name === UNCLASSIFIED_GROUP
)

watch(
  onlyUnclassifiedGroup,
  onlyUnclassified => {
    unclassifiedExpanded.value = onlyUnclassified
  },
  { immediate: true }
)

function isCollapsibleGroup(name: string) {
  return name === UNCLASSIFIED_GROUP
}

function isGroupExpanded(name: string) {
  return !isCollapsibleGroup(name) || unclassifiedExpanded.value
}

function toggleGroup(name: string) {
  if (isCollapsibleGroup(name)) {
    unclassifiedExpanded.value = !unclassifiedExpanded.value
  }
}

function groupLabel(name: string) {
  return name && groupNames[name] ? t('fields.group.' + groupNames[name]) : name
}

function baseValue(path: string[], fallback?: JsonValue) {
  const file = active.value
  const base = props.plan ? file?.baseData : file?.currentData
  const inherited = readJsonPath(base, path)
  return inherited === undefined ? fallback : inherited
}

function overrideValue(path: string[]) {
  return readJsonPath(props.changes[active.value?.filename ?? ''], path)
}

function value(path: string[], fallback?: JsonValue) {
  const changed = overrideValue(path)
  return changed === undefined ? baseValue(path, fallback) : changed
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

    <div class="oknte-editor-layout">
      <aside class="oknte-editor-nav">
        <div v-if="groups.length" class="oknte-config-groups" role="navigation" :aria-label="t('fields.files')">
          <div v-for="group in groups" :key="group.name" class="oknte-config-group">
            <button
              v-if="isCollapsibleGroup(group.name)"
              type="button"
              class="oknte-config-group-title oknte-config-group-toggle"
              :aria-expanded="isGroupExpanded(group.name)"
              @click="toggleGroup(group.name)"
            >
              <RightOutlined
                class="oknte-config-group-arrow"
                :class="{ 'oknte-config-group-arrow--expanded': isGroupExpanded(group.name) }"
              />
              <span>{{ groupLabel(group.name) }}</span>
            </button>
            <div v-else-if="groupLabel(group.name)" class="oknte-config-group-title">
              {{ groupLabel(group.name) }}
            </div>
            <template v-if="isGroupExpanded(group.name)">
              <button
                v-for="file in group.files"
                :key="file.filename"
                type="button"
                class="oknte-config-item"
                :class="{
                  'oknte-config-item--active': file.filename === active?.filename,
                  'oknte-config-item--muted': isCollapsibleGroup(group.name),
                }"
                :aria-pressed="file.filename === active?.filename"
                @click="activeFilename = file.filename"
              >
                <span class="oknte-config-item-name">{{ file.displayName }}</span>
                <span v-if="file.taskIndex" class="oknte-config-item-badge">
                  -t {{ file.taskIndex }}
                </span>
              </button>
            </template>
          </div>
        </div>
        <NoData v-else :description="t('fields.noFiles')" />
      </aside>

      <div class="oknte-editor-form">
        <div v-if="active" class="oknte-editor-content" tabindex="0" :aria-label="active.displayName">
          <header class="form-header">
            <h4>{{ active.displayName }}</h4>
            <code>{{ active.filename }}</code>
            <a-tag v-if="active.source?.pluginName || active.source?.pluginId">
              {{
                t('fields.source', {
                  plugin: active.source.pluginName || active.source.pluginId || '',
                })
              }}
              {{ active.source.pluginVersion || '' }}
            </a-tag>
            <a-tag v-else-if="active.source?.kind === 'unclassified'" color="warning">
              {{ t('fields.unclassifiedTag') }}
            </a-tag>
          </header>

          <div class="oknte-stack">
            <a-alert
              v-if="active.source?.status === 'restricted'"
              type="warning"
              show-icon
              :message="t('fields.restricted')"
            />
            <a-alert
              v-if="active.source?.kind === 'unclassified'"
              type="warning"
              show-icon
              :message="t('fields.unclassifiedHint')"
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
                :get-base-value="baseValue"
                :get-override="plan ? overrideValue : undefined"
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
        </div>

        <NoData v-else :description="t('fields.noFiles')" />
      </div>
    </div>
  </div>
</template>

<style scoped>
.oknte-editor-layout {
  display: grid;
  grid-template-columns: minmax(210px, 29%) minmax(0, 1fr);
  min-height: 360px;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 12px;
  background: var(--ant-color-fill-quaternary);
  overflow: hidden;
}

.oknte-editor-nav {
  min-width: 0;
  padding: 14px 12px;
  border-right: 1px solid var(--ant-color-border-secondary);
  background: var(--ant-color-fill-quaternary);
}

.oknte-config-groups {
  max-height: 600px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding-right: 4px;
}

.oknte-config-group-title {
  padding: 4px 12px;
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.4px;
  text-transform: uppercase;
  color: var(--ant-color-text-secondary);
}

.oknte-config-group-toggle {
  display: flex;
  align-items: center;
  gap: 6px;
  width: 100%;
  border: 0;
  border-radius: 6px;
  background: transparent;
  font-family: inherit;
  text-align: start;
  cursor: pointer;
  transition: color 0.15s ease, background-color 0.15s ease;
}

.oknte-config-group-toggle:hover {
  color: var(--ant-color-text);
  background: var(--ant-color-fill-tertiary);
}

.oknte-config-group-arrow {
  font-size: 10px;
  transition: transform 0.15s ease;
}

.oknte-config-group-arrow--expanded {
  transform: rotate(90deg);
}

.oknte-config-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding: 9px 12px;
  border: 0;
  border-left: 3px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--ant-color-text);
  font-size: 14px;
  text-align: start;
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease;
}

.oknte-config-item--muted {
  color: var(--ant-color-text-secondary);
}

.oknte-config-item:hover {
  background: var(--ant-color-primary-bg-hover);
}

.oknte-config-item--active {
  border-left-color: var(--ant-color-primary);
  background: var(--ant-color-primary-bg);
  font-weight: 600;
  color: var(--ant-color-text);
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
  padding: 16px 16px 16px 20px;
}

@media (max-width: 767px) {
  .oknte-editor-layout {
    grid-template-columns: minmax(0, 1fr);
  }

  .oknte-editor-nav {
    border-right: 0;
    border-bottom: 1px solid var(--ant-color-border-secondary);
  }

  .oknte-config-groups {
    max-height: 240px;
  }

  .oknte-editor-form {
    padding: 14px;
  }
}
</style>
