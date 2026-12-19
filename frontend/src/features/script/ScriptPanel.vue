<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { GameBindingBlock } from '@auto-mas/blocks'
import { FieldLabelWithHint, PathPickerField, ScriptHardTimeoutField, ScriptRunLimitField, SectionCard, SwitchTile } from '@auto-mas/ui'
import { usePanel, type PluginPanelContext, type PluginPanelValue } from '@auto-mas/host'
import { requestEditor } from '../../shared/editorRequests'
import { translateEditorLabel } from '../../shared/editorLabels'
import { createOperationFeedback } from '../../shared/operationFeedback'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const config = panel.values
const t = (key: string, params?: Record<string, string | number>) => translateEditorLabel(panel, key, params)
const feedback = createOperationFeedback(panel.notify)
const { working, error, run } = feedback
const fieldError = (group: string, field: string) => panel.fieldErrors.value[group + '.' + field]
const disabled = computed(() => panel.locked.value || panel.busy.value || working.value)

const runLimits = [
  { field: 'ProxyTimesLimit', kind: 'daily' },
  { field: 'RunTimesLimit', kind: 'retry' },
  { field: 'RunTimeLimit', kind: 'timeout' },
] as const
const switches = ['Enabled', 'LaunchBeforeTask', 'CloseOnFinish', 'AccountSwitch'] as const
const gameEnabled = computed(() => config.value.Game?.Enabled === true)
const launchBeforeTask = computed(() => config.value.Game?.LaunchBeforeTask === true)
const launchMode = computed(() => String(config.value.Game?.LaunchMode || 'Autoplay'))
const rootPath = ref('')
watch([() => config.value.Info?.RootPath, panel.configRevision], ([path]) => {
  rootPath.value = String(path ?? '')
}, { immediate: true })
const launchModeDisabled = computed(
  () => disabled.value || !gameEnabled.value || !launchBeforeTask.value
)
const launchModeHint = computed(() => gameEnabled.value && !launchBeforeTask.value)
const launchBubble = computed(() => t('script.launch.' + launchMode.value))

const nameDraft = ref('')
const argumentsDraft = ref('')
/** AntD InputNumber 的 v-model 值域是 string | number，清空态用 undefined 表示。 */
const waitTimeDraft = ref<number | string | undefined>(undefined)
const limitDrafts = reactive<Record<string, number | undefined>>({})
const hardLimit = ref(1)

function syncDrafts() {
  nameDraft.value = String(config.value.Info?.Name || '')
  argumentsDraft.value = String(config.value.Game?.Arguments || '')
  const waitTime = config.value.Game?.WaitTime
  waitTimeDraft.value = typeof waitTime === 'number' ? waitTime : undefined
  hardLimit.value = Number(config.value.Run?.HardTimeLimit ?? 1)
  for (const { field } of runLimits) {
    const value = config.value.Run?.[field]
    limitDrafts[field] = typeof value === 'number' ? value : undefined
  }
}

watch([config, () => panel.configRevision.value], syncDrafts, { immediate: true })

function saveField(group: string, field: string, value: PluginPanelValue) {
  if (value === config.value[group]?.[field]) return Promise.resolve()
  return run(async () => {
    const saved = await panel.saveConfig([{ group, field, value }], 'commit')
    if (!saved.ok) throw new Error(saved.message || t('common.saveFailed'))
  })
}

function commitName() {
  const next = nameDraft.value.trim()
  if (!next) {
    nameDraft.value = String(config.value.Info?.Name || '')
    return Promise.resolve()
  }
  return saveField('Info', 'Name', next)
}

function commitArguments() {
  return saveField('Game', 'Arguments', argumentsDraft.value)
}

function commitWaitTime() {
  const raw = waitTimeDraft.value
  const next =
    typeof raw === 'number' ? raw : typeof raw === 'string' && raw.trim() ? Number(raw) : NaN
  if (!Number.isFinite(next) || next < 0 || next > 9999) {
    const current = config.value.Game?.WaitTime
    waitTimeDraft.value = typeof current === 'number' ? current : undefined
    return Promise.resolve()
  }
  return saveField('Game', 'WaitTime', next)
}

function saveRun(field: string, value: number | undefined) {
  if (value !== undefined && !disabled.value) void saveField('Run', field, value)
}

function chooseRoot() {
  return run(async () => {
    const { path: picked } = await panel.pickPath({ mode: 'folder', defaultPath: rootPath.value || undefined })
    if (!picked) return
    const revision = panel.configRevision.value
    const result = await requestEditor<{ rootPath: string }>(panel, 'PUT', '/root', { rootPath: picked })
    if (revision === panel.configRevision.value) rootPath.value = result.rootPath
    panel.notify('success', t('common.saved'))
  })
}

const replayHint = computed(() =>
  panel.groups.value.find(group => group.name === 'Run')?.hints.find(
    hint => hint.field === 'failure_replay_enabled'
  )
)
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

    <SectionCard variant="plain" :title="t('script.installation')">
      <a-row :gutter="24">
        <a-col :xs="24" :md="12">
          <a-form-item
            :validate-status="fieldError('Info', 'Name') ? 'error' : undefined"
            :help="fieldError('Info', 'Name')"
          >
            <template #label>
              <FieldLabelWithHint :text="t('config.Info.Name')" variant="form" />
            </template>
            <a-input
              v-model:value="nameDraft"
              size="large"
              :disabled="disabled"
              @blur="commitName"
              @press-enter="commitName"
            />
          </a-form-item>
        </a-col>
        <a-col :xs="24" :md="12">
          <a-form-item
            :validate-status="fieldError('Info', 'RootPath') ? 'error' : undefined"
            :help="fieldError('Info', 'RootPath')"
          >
            <template #label>
              <FieldLabelWithHint
                :text="t('config.Info.RootPath')"
                :hint="t('script.rootHint')"
                variant="form"
              />
            </template>
            <PathPickerField
              :model-value="rootPath"
              mode="folder"
              :placeholder="t('script.noRoot')"
              :pick-label="t('script.chooseRoot')"
              :disabled="disabled"
              @pick="chooseRoot"
            />
          </a-form-item>
        </a-col>
      </a-row>

    </SectionCard>

    <GameBindingBlock :panel="panel" />

    <SectionCard variant="plain" :title="t('script.game')">
      <a-form-item
        :validate-status="fieldError('Game', 'LaunchMode') ? 'error' : undefined"
        :help="fieldError('Game', 'LaunchMode')"
      >
        <template #label>
          <FieldLabelWithHint :text="t('config.Game.LaunchMode')" variant="form" />
        </template>
        <a-radio-group
          :value="launchMode"
          button-style="solid"
          :disabled="launchModeDisabled"
          @change="(event: { target: { value: string } }) => saveField('Game', 'LaunchMode', event.target.value)"
        >
          <a-radio-button value="Autoplay">{{ t('config.Game.LaunchMode.options.Autoplay') }}</a-radio-button>
          <a-radio-button value="LauncherUi">{{ t('config.Game.LaunchMode.options.LauncherUi') }}</a-radio-button>
        </a-radio-group>
        <p v-if="launchModeHint" class="oknte-field-hint">
          {{ t('script.launchModeNeedsLaunchBeforeTask') }}
        </p>
      </a-form-item>

      <a-row :gutter="24">
        <a-col :xs="24" :md="12">
          <a-form-item
            :validate-status="fieldError('Game', 'Arguments') ? 'error' : undefined"
            :help="fieldError('Game', 'Arguments')"
          >
            <template #label>
              <FieldLabelWithHint
                :text="t('config.Game.Arguments')"
                :hint="t('script.argumentsHint')"
                variant="form"
              />
            </template>
            <a-input
              v-model:value="argumentsDraft"
              size="large"
              :placeholder="t('script.argumentsPlaceholder')"
              :disabled="disabled || !gameEnabled"
              @blur="commitArguments"
              @press-enter="commitArguments"
            />
          </a-form-item>
        </a-col>
        <a-col :xs="24" :md="12">
          <a-form-item
            :validate-status="fieldError('Game', 'WaitTime') ? 'error' : undefined"
            :help="fieldError('Game', 'WaitTime')"
          >
            <template #label>
              <FieldLabelWithHint
                :text="t('config.Game.WaitTime')"
                :hint="t('script.waitTimeHint')"
                variant="form"
              />
            </template>
            <a-input-number
              v-model:value="waitTimeDraft"
              size="large"
              :min="0"
              :max="9999"
              :precision="0"
              :disabled="disabled || !gameEnabled"
              style="width: 100%"
              @blur="commitWaitTime"
              @press-enter="commitWaitTime"
            />
          </a-form-item>
        </a-col>
      </a-row>

      <a-alert class="oknte-plan-hint" type="info" show-icon :message="launchBubble" />

      <a-row :gutter="[24, 12]">
        <a-col v-for="field in switches" :key="field" :xs="24" :md="12">
          <SwitchTile
            :title="t('config.Game.' + field)"
            :description="t('script.switchHint.' + field)"
            :checked="config.Game?.[field] === true"
            :disabled="disabled || (field === 'LaunchBeforeTask' && !gameEnabled)
              || (field === 'AccountSwitch' && (!gameEnabled || !launchBeforeTask))"
            @change="checked => saveField('Game', field, checked)"
          />
        </a-col>
      </a-row>
    </SectionCard>

    <SectionCard variant="plain" :title="t('script.limits')">
      <fieldset :disabled="disabled" class="oknte-run-limits">
        <ScriptHardTimeoutField
          v-model:value="hardLimit"
          full-width
          @save="saveRun('HardTimeLimit', hardLimit)"
        />
        <a-row :gutter="24">
          <a-col v-for="{ field, kind } in runLimits" :key="field" :xs="24" :md="8">
            <ScriptRunLimitField
              v-model="limitDrafts[field]"
              :kind="kind"
              :label="t('config.Run.' + field)"
              :hint="t('script.limitHint.' + field)"
              enhanced
              @save="saveRun(field, $event)"
            />
          </a-col>
        </a-row>
        <SwitchTile
          v-if="replayHint"
          :checked="config.Run?.failure_replay_enabled === true"
          :title="panel.t('script.config.Run.failure_replay_enabled.label')"
          :description="panel.t('script.config.Run.failure_replay_enabled.tip')"
          :disabled="disabled || !replayHint.editable"
          @change="saveField('Run', 'failure_replay_enabled', $event)"
        />
      </fieldset>
    </SectionCard>
  </a-form>
</template>
