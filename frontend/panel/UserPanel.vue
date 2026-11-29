<script setup lang="ts">
import { computed, onMounted, ref, shallowRef, watch } from 'vue'
import { input, PanelRequestError, selection, usePanel } from './bridge'
import ConfigEditor, { type EditorDetail } from './ConfigEditor.vue'
import { useEditorDraft } from './editorDraft'

const panel = usePanel()
const { t, config, disabled, error, status } = panel
const draft = useEditorDraft()
const { changes, invalid, hasInvalid } = draft
const detail = shallowRef<EditorDetail & { configPath: string | null }>()
const taskIndex = ref(2)
const exitOnFinish = ref(true)
const preview = ref<string[]>([])
const previewError = ref('')
const taskIndexes = Array.from({ length: 19 }, (_, index) => index + 1)
const quickConfig = computed(() => config.value.Info?.IfQuickConfig !== false)
const hasChanges = computed(() => Object.keys(changes.value).length > 0)
const taskDirty = computed(() => taskIndex.value !== config.value.Task?.TaskIndex ||
  exitOnFinish.value !== config.value.Task?.ExitOnFinish)

watch([
  () => config.value.Task?.TaskIndex,
  () => config.value.Task?.ExitOnFinish,
], ([index, exit]) => {
  if (typeof index === 'number') taskIndex.value = index
  if (typeof exit === 'boolean') exitOnFinish.value = exit
}, { immediate: true })

watch([taskIndex, exitOnFinish, () => Boolean(config.value.Task)], ([index, exit, ready], _, onCleanup) => {
  preview.value = []
  previewError.value = ''
  if (!ready) return
  let current = true
  const timer = window.setTimeout(async () => {
    try {
      const reply = await panel.editor<{ argv: string[] }>('POST', '/task-preview', { taskIndex: index, exitOnFinish: exit })
      if (current) preview.value = reply.argv
    } catch (cause) {
      if (current) previewError.value = cause instanceof Error ? cause.message : String(cause)
    }
  }, 150)
  onCleanup(() => {
    current = false
    window.clearTimeout(timer)
  })
}, { immediate: true })

function saveTask() {
  return panel.run(async () => {
    await panel.save([
      { group: 'Task', field: 'TaskIndex', value: taskIndex.value },
      { group: 'Task', field: 'ExitOnFinish', value: exitOnFinish.value },
    ])
    status.value = t('common.saved')
  })
}

type UserDetail = NonNullable<typeof detail.value>
const list = () => panel.editor<UserDetail>('POST', '/configs/list')

function load() {
  return panel.run(async () => {
    detail.value = await list()
  })
}

function saveConfigs() {
  return panel.run(async () => {
    const discardSaved = (files: string[]) => {
      const saved = new Set(files.map(filename => filename.toLowerCase()))
      for (const filename of Object.keys(changes.value)) {
        if (saved.has(filename.toLowerCase())) delete changes.value[filename]
      }
      return saved
    }
    let updated: string[]
    try {
      const result = await panel.editor<{ updatedFiles: string[] }>('PUT', '/configs', { configs: changes.value })
      updated = result.updatedFiles
    } catch (cause) {
      if (!(cause instanceof PanelRequestError) || cause.status !== 500 || !cause.updatedFiles.length) throw cause
      const names = discardSaved(cause.updatedFiles)
      status.value = t('user.partial', { files: cause.updatedFiles.join(', ') })
      try {
        const latest = await list()
        const replacements = new Map(latest.files.map(file => [file.filename.toLowerCase(), file]))
        const previous = detail.value!
        detail.value = {
          ...latest,
          files: previous.files.flatMap(file => {
            const name = file.filename.toLowerCase()
            if (!names.has(name)) return [file]
            const replacement = replacements.get(name)
            return replacement ? [replacement] : []
          }),
        }
      } catch (refreshError) {
        throw new Error(t('user.partialRefreshFailed', { error: String(refreshError), saveError: cause.message }))
      }
      throw cause
    }

    discardSaved(updated)
    status.value = t('common.saved')
    detail.value = await list()
  })
}

watch(quickConfig, enabled => {
  if (enabled && !detail.value && !disabled.value) void load()
})

onMounted(async () => {
  await panel.run(panel.initialize)
  if (quickConfig.value && !disabled.value) await load()
})
</script>

<template>
  <div class="stack">
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="status" role="status">{{ status }}</p>
    <fieldset :disabled="disabled" class="stack">
      <legend>{{ t('user.task') }}</legend>
      <label>
        {{ t('config.Task.TaskIndex') }}
        <select :value="taskIndex" @change="taskIndex = Number(selection($event).value)">
          <option v-for="index in taskIndexes" :key="index" :value="index">
            {{ index }} · {{ t('user.tasks.' + index) }}
          </option>
        </select>
      </label>
      <label class="inline">
        <input type="checkbox" :checked="exitOnFinish" @change="exitOnFinish = input($event).checked" />
        {{ t('config.Task.ExitOnFinish') }}
      </label>
      <div class="output" aria-live="polite">
        <p class="field-hint">{{ t('user.preview') }}</p>
        <pre v-if="preview.length">{{ JSON.stringify(preview) }}</pre>
        <p v-else-if="previewError" role="alert">{{ previewError }}</p>
      </div>
      <div class="actions">
        <button type="button" :disabled="!taskDirty" @click="saveTask">{{ t('user.saveTask') }}</button>
      </div>
    </fieldset>

    <section class="section stack">
      <h2>{{ t('user.configs') }}</h2>
      <template v-if="quickConfig">
        <p v-if="detail?.configPath" class="field-hint">{{ detail.configPath }}</p>
        <ConfigEditor v-if="detail" :panel="panel" :detail="detail" :changes="changes" :invalid="invalid"
          @change="draft.change" @invalid="draft.markInvalid" />
        <div class="actions">
          <button type="button" :disabled="disabled || hasChanges || hasInvalid" @click="load">{{ t('common.reload') }}</button>
          <button type="button" :disabled="disabled || !hasChanges || hasInvalid" @click="saveConfigs">{{ t('user.saveConfigs') }}</button>
        </div>
        <p v-if="hasInvalid" role="alert">{{ t('fields.invalidJson') }}</p>
      </template>
      <p v-else>{{ t('user.quickConfigOff') }}</p>
    </section>
  </div>
</template>
