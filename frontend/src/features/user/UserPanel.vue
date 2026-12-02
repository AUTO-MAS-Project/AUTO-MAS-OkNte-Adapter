<script setup lang="ts">
import { computed, onMounted, ref, shallowRef, watch } from 'vue'
import { HistoryOutlined, ReloadOutlined, SaveOutlined } from '@ant-design/icons-vue'
import { FieldLabelWithHint, SectionCard, SwitchTile } from '@auto-mas/ui'
import { PanelRequestError, usePanel, type HostPluginPanelContext } from '../../shared/bridge'
import ConfigEditor from './ConfigEditor.vue'
import type { EditorDetail } from './editorTypes'
import { useEditorDraft } from '../../shared/editorDraft'

const props = defineProps<{ panel: HostPluginPanelContext }>()
const panel = usePanel(props.panel)
const { t, config, disabled, working, error, status } = panel

type PlanOption = { value: string; label: string }

const draft = useEditorDraft()
const { changes, invalid, hasInvalid } = draft
const detail = shallowRef<EditorDetail & { configPath: string | null }>()
const taskIndex = ref(2)
const exitOnFinish = ref(true)
const preview = ref<string[]>([])
const previewError = ref('')
const plans = shallowRef<PlanOption[]>([])
const plansError = ref('')
const taskIndexes = Array.from({ length: 19 }, (_, index) => index + 1)

const quickConfig = computed(() => config.value.Info?.IfQuickConfig !== false)
const planMode = computed(() => String(config.value.Info?.PlanMode ?? 'Fixed'))
const planBound = computed(() => planMode.value !== 'Fixed')
const hasChanges = computed(() => Object.keys(changes.value).length > 0)
const taskDirty = computed(
  () =>
    taskIndex.value !== config.value.Task?.TaskIndex ||
    exitOnFinish.value !== config.value.Task?.ExitOnFinish
)
const taskOptions = computed(() =>
  taskIndexes.map(index => ({
    value: index,
    label: `${index} · ${t('user.tasks.' + index)}`,
  }))
)
const canRestore = computed(() => panel.host.hasBackupTargets?.value === true)

watch(
  [() => config.value.Task?.TaskIndex, () => config.value.Task?.ExitOnFinish],
  ([index, exit]) => {
    if (typeof index === 'number') taskIndex.value = index
    if (typeof exit === 'boolean') exitOnFinish.value = exit
  },
  { immediate: true }
)

watch(
  [taskIndex, exitOnFinish, () => Boolean(config.value.Task)],
  ([index, exit, ready], _, onCleanup) => {
    preview.value = []
    previewError.value = ''
    // 计划表接管任务序号时，账号侧不再预览自身参数。
    if (!ready || planBound.value) return
    let current = true
    const timer = window.setTimeout(async () => {
      try {
        const reply = await panel.editor<{ argv: string[] }>('POST', '/task-preview', {
          taskIndex: index,
          exitOnFinish: exit,
        })
        if (current) preview.value = reply.argv
      } catch (cause) {
        if (current) previewError.value = cause instanceof Error ? cause.message : String(cause)
      }
    }, 150)
    onCleanup(() => {
      current = false
      window.clearTimeout(timer)
    })
  },
  { immediate: true }
)

function saveTask() {
  return panel.run(async () => {
    await panel.save([
      { group: 'Task', field: 'TaskIndex', value: taskIndex.value },
      { group: 'Task', field: 'ExitOnFinish', value: exitOnFinish.value },
    ])
    panel.notify(t('common.saved'))
  })
}

type UserDetail = NonNullable<typeof detail.value>
const list = () => panel.editor<UserDetail>('POST', '/configs/list')

function load() {
  return panel.run(async () => {
    detail.value = await list()
  })
}

function loadPlans() {
  return panel.run(async () => {
    plansError.value = ''
    try {
      plans.value = await panel.editor<PlanOption[]>('GET', '/plans')
    } catch (cause) {
      plansError.value = cause instanceof Error ? cause.message : String(cause)
    }
  })
}

function savePlanMode(value: unknown) {
  const next = String(value)
  if (next === planMode.value) return Promise.resolve()
  return panel.run(async () => {
    await panel.saveField('Info', 'PlanMode', next)
    panel.notify(t('common.saved'))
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
      const result = await panel.editor<{ updatedFiles: string[] }>('PUT', '/configs', {
        configs: changes.value,
      })
      updated = result.updatedFiles
    } catch (cause) {
      if (
        !(cause instanceof PanelRequestError) ||
        cause.status !== 500 ||
        !cause.updatedFiles.length
      )
        throw cause
      const names = discardSaved(cause.updatedFiles)
      status.value = t('user.partial', { files: cause.updatedFiles.join(', ') })
      panel.notify(status.value, 'warning')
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
        throw new Error(
          t('user.partialRefreshFailed', {
            error: String(refreshError),
            saveError: cause.message,
          })
        )
      }
      throw cause
    }

    discardSaved(updated)
    panel.notify(t('common.saved'))
    detail.value = await list()
  })
}

watch(quickConfig, enabled => {
  if (enabled && !detail.value && !disabled.value) void load()
})

onMounted(() => {
  void loadPlans()
  if (quickConfig.value && !disabled.value) void load()
})
</script>

<template>
  <a-form layout="vertical" class="oknte-panel">
    <a-alert
      v-if="error"
      type="error"
      show-icon
      closable
      :message="error"
      @close="error = ''"
    />
    <a-alert
      v-if="status"
      type="warning"
      show-icon
      closable
      :message="status"
      @close="status = ''"
    />

    <SectionCard variant="plain" :title="t('user.plan')">
      <a-row :gutter="24" align="middle">
        <a-col :xs="24" :md="12">
          <a-form-item
            :validate-status="panel.fieldError('Info', 'PlanMode') ? 'error' : undefined"
            :help="panel.fieldError('Info', 'PlanMode') || plansError || undefined"
          >
            <template #label>
              <FieldLabelWithHint
                :text="t('config.Info.PlanMode')"
                :hint="t('user.planHint')"
                variant="form"
              />
            </template>
            <a-select
              size="large"
              :value="planMode"
              :disabled="disabled"
              style="width: 100%"
              @change="savePlanMode"
            >
              <a-select-option value="Fixed">
                {{ t('config.Info.PlanMode.options.Fixed') }}
              </a-select-option>
              <a-select-option v-for="plan in plans" :key="plan.value" :value="plan.value">
                {{ plan.label }}
              </a-select-option>
            </a-select>
          </a-form-item>
        </a-col>
      </a-row>
      <a-alert v-if="planBound" type="info" show-icon :message="t('user.planPriority')" />
    </SectionCard>

    <SectionCard variant="plain" :title="t('user.task')">
      <template #actions>
        <a-space wrap>
          <a-button
            v-if="canRestore"
            size="small"
            :disabled="disabled"
            @click="panel.host.openRestoreModal?.()"
          >
            <template #icon><HistoryOutlined /></template>
            {{ t('user.restore') }}
          </a-button>
          <a-button
            type="primary"
            :disabled="disabled || !taskDirty"
            :loading="working"
            @click="saveTask"
          >
            <template #icon><SaveOutlined /></template>
            {{ t('user.saveTask') }}
          </a-button>
        </a-space>
      </template>

      <a-row :gutter="24" align="middle">
        <a-col :xs="24" :md="14">
          <a-form-item
            :validate-status="panel.fieldError('Task', 'TaskIndex') ? 'error' : undefined"
            :help="panel.fieldError('Task', 'TaskIndex') || (planBound ? t('user.taskFromPlan') : '')"
          >
            <template #label>
              <FieldLabelWithHint
                :text="t('config.Task.TaskIndex')"
                :hint="t('user.taskIndexHint')"
                variant="form"
              />
            </template>
            <a-select
              size="large"
              show-search
              option-filter-prop="label"
              :value="taskIndex"
              :options="taskOptions"
              :disabled="disabled || planBound"
              style="width: 100%"
              @change="(val: unknown) => { taskIndex = Number(val) }"
            />
          </a-form-item>
        </a-col>
        <a-col :xs="24" :md="10">
          <SwitchTile
            :title="t('config.Task.ExitOnFinish')"
            :description="t('user.exitOnFinishHint')"
            :checked="exitOnFinish"
            :disabled="disabled"
            @update:checked="(checked: boolean) => { exitOnFinish = checked }"
          />
        </a-col>
      </a-row>

      <div class="oknte-preview-box" aria-live="polite">
        <span class="oknte-field-hint">{{ t('user.preview') }}</span>
        <pre v-if="preview.length" class="oknte-code-block">{{ JSON.stringify(preview) }}</pre>
        <a-alert v-else-if="previewError" type="error" show-icon :message="previewError" />
      </div>
    </SectionCard>

    <SectionCard variant="plain" :title="t('user.configs')">
      <template v-if="quickConfig" #actions>
        <a-space wrap>
          <a-button
            :disabled="disabled || hasChanges || hasInvalid"
            :loading="working"
            @click="load"
          >
            <template #icon><ReloadOutlined /></template>
            {{ t('common.reload') }}
          </a-button>
          <a-button
            type="primary"
            :disabled="disabled || !hasChanges || hasInvalid"
            :loading="working"
            @click="saveConfigs"
          >
            <template #icon><SaveOutlined /></template>
            {{ t('user.saveConfigs') }}
          </a-button>
        </a-space>
      </template>

      <template v-if="quickConfig">
        <div v-if="detail?.configPath" class="oknte-meta-path">
          <span>{{ detail.configPath }}</span>
        </div>
        <a-spin v-if="!detail && working" />
        <ConfigEditor
          v-if="detail"
          :panel="panel"
          :detail="detail"
          :changes="changes"
          :invalid="invalid"
          @change="draft.change"
          @invalid="draft.markInvalid"
        />
        <a-alert
          v-if="hasInvalid"
          type="error"
          show-icon
          :message="t('fields.invalidJson')"
          style="margin-top: 12px"
        />
      </template>
      <a-alert v-else type="info" show-icon :message="t('user.quickConfigOff')" />
    </SectionCard>
  </a-form>
</template>
