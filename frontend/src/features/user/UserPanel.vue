<script setup lang="ts">
import { selectPopupProps } from '../../shared/selectProps'
import { computed, provide, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { HistoryOutlined, ReloadOutlined } from '@ant-design/icons-vue'
import { FieldLabelWithHint, SectionCard, SwitchTile } from '@auto-mas/ui'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { PanelRequestError, requestEditor } from '../../shared/editorRequests'
import { translateEditorLabel } from '../../shared/editorLabels'
import { createOperationFeedback, operationFeedbackKey } from '../../shared/operationFeedback'
import type { JsonValue } from '../../shared/configTypes'
import ConfigEditor from './ConfigEditor.vue'
import type { EditorDetail } from './editorTypes'
import {
  accountDraftKey,
  clearPendingAccountDraft,
  readPendingAccountDraft,
  writePendingAccountDraft,
} from './pendingAccountDrafts'
import { useEditorDraft } from '../../shared/editorDraft'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const config = panel.values
const t = (key: string, params?: Record<string, string | number>) => translateEditorLabel(panel, key, params)
const feedback = createOperationFeedback(panel.notify)
provide(operationFeedbackKey, feedback)
const { working, error, run, status } = feedback
const fieldError = (group: string, field: string) => panel.fieldErrors.value[group + '.' + field]
const disabled = computed(() => panel.locked.value || panel.busy.value || working.value)
const editorDisabled = computed(() => panel.locked.value || panel.busy.value || (working.value && !saving.value))

type PlanOption = { value: string; label: string }

const draft = useEditorDraft()
const { changes, invalid, hasInvalid } = draft
const draftKey = accountDraftKey(panel.target)
const detail = shallowRef<EditorDetail & { configPath: string | null }>()
const taskIndex = ref(2)
const exitOnFinish = ref(true)
const preview = ref<string[]>([])
const previewError = ref('')
const plans = shallowRef<PlanOption[]>([])
const plansError = ref('')
const taskNames = [
  'LauncherTask', 'DailyRoutineTask', 'FishingTask', 'AnomalyTask', 'AnomalyHunter',
  'RhythmTask', 'OwnerSelectionTask', 'AutoHeistTask', 'BagelAITools', 'WhirlwindTask',
  'DSDFarmTask', 'CombatDetectionTestTask', 'DiagnosisTask', 'DailyClaimTask', 'GiftTask',
  'CoffeeTask', 'FountainTask', 'FurnitureTask', 'CinemaDateTask',
]

const quickConfig = computed(() => config.value.Info?.IfQuickConfig !== false)
const planMode = computed(() => String(config.value.Info?.PlanMode ?? 'Fixed'))
const planBound = computed(() => planMode.value !== 'Fixed')
const hasChanges = computed(() => Object.keys(changes.value).length > 0)
const taskOptions = computed(() =>
  taskNames.map((name, offset) => ({
    value: offset + 1,
    label: t('user.taskOption', { index: offset + 1, name, task: t('user.tasks.' + (offset + 1)) }),
  }))
)
const effectiveTaskIndex = computed(() => (planBound.value ? 2 : taskIndex.value))
const command = computed(() => preview.value.join(' '))
const canRestore = computed(() => panel.hasBackupTargets?.value === true)

watch(
  [() => config.value.Task?.TaskIndex, () => config.value.Task?.ExitOnFinish],
  ([index, exit]) => {
    if (typeof index === 'number') taskIndex.value = index
    if (typeof exit === 'boolean') exitOnFinish.value = exit
  },
  { immediate: true }
)

watch(
  [effectiveTaskIndex, exitOnFinish, () => Boolean(config.value.Task)],
  ([index, exit, ready], _, onCleanup) => {
    preview.value = []
    previewError.value = ''
    if (!ready) return
    let current = true
    const timer = window.setTimeout(async () => {
      try {
        const reply = await requestEditor<{ argv: string[] }>(panel, 'POST', '/task-preview', {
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

let ownHostSaves = 0

function saveTask(field: 'TaskIndex' | 'ExitOnFinish', value: number | boolean) {
  return run(async () => {
    ownHostSaves++
    try {
      const saved = await panel.saveConfig([{ group: 'Task', field, value }], 'commit')
      if (!saved.ok) throw new Error(saved.message || t('common.saveFailed'))
    } finally {
      ownHostSaves--
    }
  })
}

type UserDetail = NonNullable<typeof detail.value>
const list = () => requestEditor<UserDetail>(panel, 'POST', '/configs/list')

let refreshing = false

function syncPendingDraft() {
  writePendingAccountDraft(draftKey, {
    changes: changes.value,
    invalid: invalid.value,
    failed: saveFailed.value,
  })
}

async function refreshConfigs(restorePending = false) {
  if (refreshing) return
  refreshing = true
  let shouldResumeSave = false
  await run(async () => {
    try {
      const latest = await list()
      if (unmounted) return
      const pending = restorePending ? readPendingAccountDraft(draftKey) : undefined
      if (pending) {
        changes.value = pending.changes
        invalid.value = pending.invalid
        saveFailed.value = pending.failed
        shouldResumeSave = !pending.failed && Object.keys(pending.changes).length > 0
      } else {
        draft.reset()
        saveFailed.value = false
        clearPendingAccountDraft(draftKey)
      }
      detail.value = latest
    } catch (cause) {
      if (unmounted) return
      throw cause
    } finally {
      refreshing = false
    }
  })
  if (shouldResumeSave && !unmounted && !hasInvalid.value && !panel.locked.value) {
    void saveConfigs()
  }
}

function load() {
  return run(async () => {
    if ((hasChanges.value || hasInvalid.value) &&
      !(await panel.confirm({ message: t('user.discardEdits'), danger: true })).confirmed) return
    const latest = await list()
    if (unmounted) return
    draft.reset()
    saveFailed.value = false
    clearPendingAccountDraft(draftKey)
    detail.value = latest
  })
}

function loadPlans() {
  return run(async () => {
    plansError.value = ''
    try {
      plans.value = await requestEditor<PlanOption[]>(panel, 'GET', '/plans')
    } catch (cause) {
      plansError.value = cause instanceof Error ? cause.message : String(cause)
    }
  })
}

function savePlanMode(value: unknown) {
  const next = String(value)
  if (next === planMode.value) return Promise.resolve()
  return run(async () => {
    ownHostSaves++
    try {
      const saved = await panel.saveConfig([{ group: 'Info', field: 'PlanMode', value: next }], 'commit')
      if (!saved.ok) throw new Error(saved.message || t('common.saveFailed'))
    } finally {
      ownHostSaves--
    }
  })
}

const saving = ref(false)
const saveFailed = ref(false)
let unmounted = false

function handleEditorChange(file: string, path: string[], val: JsonValue) {
  saveFailed.value = false
  draft.change(file, path, val)
  syncPendingDraft()
  void saveConfigs()
}

function handleEditorInvalid(file: string, path: string[], text?: string) {
  draft.markInvalid(file, path, text)
  syncPendingDraft()
  if (text === undefined && !saveFailed.value) void saveConfigs()
}

function retrySaveConfigs() {
  saveFailed.value = false
  syncPendingDraft()
  void saveConfigs()
}

async function saveConfigs() {
  if (unmounted || saving.value || !hasChanges.value || hasInvalid.value || panel.locked.value) return
  saving.value = true
  let succeeded = false
  await run(async () => {
    const discardSaved = (files: string[], submitted: typeof changes.value) => {
      const saved = new Set(files.map(filename => filename.toLowerCase()))
      for (const filename of Object.keys(changes.value)) {
        if (saved.has(filename.toLowerCase()) && changes.value[filename] === submitted[filename]) {
          delete changes.value[filename]
        }
      }
      return saved
    }
    while (!unmounted && hasChanges.value && !hasInvalid.value && !panel.locked.value) {
      const submitted = { ...changes.value }
      syncPendingDraft()
      try {
        const result = await requestEditor<{ updatedFiles: string[] }>(panel, 'PUT', '/configs', {
          configs: submitted,
        })
        discardSaved(result.updatedFiles, submitted)
        syncPendingDraft()
      } catch (cause) {
        // 宿主切换账号时会同步 abort 在途请求：保留草稿待切回原账号自动续传，不误报错误。
        if (unmounted) return
        saveFailed.value = true
        if (
          !(cause instanceof PanelRequestError) ||
          cause.status !== 500 ||
          !cause.updatedFiles.length
        ) {
          syncPendingDraft()
          throw cause
        }
        const names = discardSaved(cause.updatedFiles, submitted)
        syncPendingDraft()
        status.value = t('user.partial', { files: cause.updatedFiles.join(', ') })
        panel.notify('warning', status.value)
        try {
          const latest = await list()
          if (unmounted) return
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
          if (unmounted) return
          throw new Error(
            t('user.partialRefreshFailed', {
              error: String(refreshError),
              saveError: cause.message,
            })
          )
        }
        throw cause
      }
    }

    if (!unmounted) {
      try {
        detail.value = await list()
      } catch (cause) {
        if (unmounted) return
        throw cause
      }
    }
    saveFailed.value = false
    syncPendingDraft()
    succeeded = true
  })
  saving.value = false
  if (succeeded && !unmounted && hasChanges.value && !hasInvalid.value && !saveFailed.value && !panel.locked.value) {
    void saveConfigs()
  }
}

watch([quickConfig, panel.locked], ([enabled, locked]) => {
  if (enabled && !locked && !detail.value) void refreshConfigs(true)
  if (enabled && !locked && hasChanges.value && !hasInvalid.value && !saveFailed.value) void saveConfigs()
  if (!enabled) void saveConfigs()
}, { immediate: true })

// 原生 GUI 会话结束、切换配置来源或宿主执行配置恢复后，自动重拉原生配置列表。
watch(() => panel.nativeSessionActive?.value, (active, previous) => {
  if (previous && !active && quickConfig.value && !panel.locked.value) void refreshConfigs()
})

watch(() => config.value.Info?.Base, (next, previous) => {
  if (previous !== undefined && next !== previous && quickConfig.value && !panel.locked.value) {
    void load()
  }
})

const stopConfigReloaded = panel.onConfigReloaded(() => {
  if (
    ownHostSaves === 0 &&
    quickConfig.value &&
    !panel.locked.value &&
    !saving.value &&
    !hasChanges.value &&
    !hasInvalid.value
  ) {
    void refreshConfigs()
  }
})

function flushOnExit(event: FocusEvent) {
  const next = event.relatedTarget
  if (next instanceof Element && !next.closest('.mas-plugin-root') && !saveFailed.value) {
    void saveConfigs()
  }
}

onBeforeUnmount(() => {
  unmounted = true
  stopConfigReloaded()
  syncPendingDraft()
})

onMounted(() => void loadPlans())
</script>

<template>
  <a-form layout="vertical" class="oknte-panel" @focusout="flushOnExit">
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

    <SectionCard variant="plain" :title="t('user.task')">
      <a-row :gutter="24" align="middle">
        <a-col :xs="24" :md="12">
          <a-form-item
            :validate-status="fieldError('Info', 'PlanMode') ? 'error' : undefined"
            :help="fieldError('Info', 'PlanMode') || plansError || undefined"
          >
            <template #label>
              <FieldLabelWithHint
                :text="t('config.Info.PlanMode')"
                :hint="t('user.planHint')"
                variant="form"
              />
            </template>
            <a-select
              v-bind="selectPopupProps"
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
      <a-alert v-if="planBound" class="oknte-plan-hint" type="info" show-icon :message="t('user.planPriority')" />
      <a-row :gutter="24" align="middle">
        <a-col :xs="24" :md="12">
          <a-form-item
            :validate-status="fieldError('Task', 'TaskIndex') ? 'error' : undefined"
            :help="fieldError('Task', 'TaskIndex') || (planBound ? t('user.taskFromPlan') : '')"
          >
            <template #label>
              <FieldLabelWithHint
                :text="t('config.Task.TaskIndex')"
                :hint="t('user.taskIndexHint')"
                variant="form"
              />
            </template>
            <a-select
              v-bind="selectPopupProps"
              size="large"
              show-search
              option-filter-prop="label"
              :value="taskIndex"
              :options="taskOptions"
              :disabled="disabled || planBound"
              style="width: 100%"
              @change="(val: unknown) => saveTask('TaskIndex', Number(val))"
            />
          </a-form-item>
        </a-col>
        <a-col :xs="24" :md="12">
          <a-form-item :help="previewError || undefined">
            <template #label>
              <FieldLabelWithHint :text="t('user.preview')" :hint="t('user.previewHint')" variant="form" />
            </template>
            <a-input size="large" readonly :value="command" />
          </a-form-item>
        </a-col>
      </a-row>
      <SwitchTile
        class="oknte-exit-tile"
        :title="t('config.Task.ExitOnFinish')"
        :description="t('user.exitOnFinishHint')"
        :checked="exitOnFinish"
        :disabled="disabled"
        @change="checked => saveTask('ExitOnFinish', checked)"
      />
    </SectionCard>

    <SectionCard variant="plain" :title="t('user.configs')">
      <template #actions>
        <a-space wrap>
          <a-button v-if="canRestore" size="small" :disabled="disabled || hasChanges || hasInvalid"
            @click="panel.openRestoreModal?.()">
            <template #icon><HistoryOutlined /></template>
            {{ t('user.restore') }}
          </a-button>
          <a-button v-if="quickConfig" size="small" :disabled="disabled" @click="load">
            <template #icon><ReloadOutlined /></template>
            {{ t('common.reload') }}
          </a-button>
          <a-button v-if="quickConfig && saveFailed && hasChanges" type="primary" size="small"
            :disabled="disabled || hasInvalid" @click="retrySaveConfigs">
            {{ t('common.retry') }}
          </a-button>
          <span v-if="saving" role="status" class="oknte-saving-hint">{{ t('common.saving') }}</span>
        </a-space>
      </template>

      <template v-if="quickConfig">
        <a-spin v-if="!detail && working" />
        <ConfigEditor
          :disabled="editorDisabled"
          v-if="detail"
          :panel="panel"
          :detail="detail"
          :changes="changes"
          :invalid="invalid"
          @change="handleEditorChange"
          @invalid="handleEditorInvalid"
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
