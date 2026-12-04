<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { FolderOpenOutlined } from '@ant-design/icons-vue'
import { FieldLabelWithHint, SectionCard, SwitchTile } from '@auto-mas/ui'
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

const derivedFields = ['ScriptPath', 'ConfigPath', 'LogPath', 'ConfigPathMode'] as const
const runLimits = ['HardTimeLimit', 'ProxyTimesLimit', 'RunTimeLimit', 'RunTimesLimit'] as const
/** 各运行限制的最小值；按字符串索引，避免模板 v-for 变量被放宽后索引失败。 */
const runLimitMin: Record<string, number> = {
  HardTimeLimit: 1,
  ProxyTimesLimit: 0,
  RunTimeLimit: 1,
  RunTimesLimit: 1,
}
/** 直启 HTGame.exe 会卡界面，必须经启动器；此处只做前端拦截提示。 */
const CLIENT_EXE = 'htgame.exe'
const gameEnabled = computed(() => config.value.Game?.Enabled === true)
const launchBeforeTask = computed(() => config.value.Game?.LaunchBeforeTask === true)
const launchMode = computed(() => String(config.value.Game?.LaunchMode || 'Autoplay'))
type RootLayout = {
  rootPath: string
  scriptPath: string
  configPath: string
  logPath: string
  configPathMode: string
}
const selectedRoot = ref<RootLayout>()
watch(panel.configRevision, () => {
  selectedRoot.value = undefined
})
const rootPath = computed(() => selectedRoot.value?.rootPath ?? String(config.value.Info?.RootPath || ''))
const scriptPaths = computed(() => selectedRoot.value ? {
  ScriptPath: selectedRoot.value.scriptPath,
  ConfigPath: selectedRoot.value.configPath,
  LogPath: selectedRoot.value.logPath,
  ConfigPathMode: selectedRoot.value.configPathMode,
} : config.value.Script)
const launcherPath = computed(() => String(config.value.Game?.Path || ''))
const launchModeDisabled = computed(
  () => disabled.value || !gameEnabled.value || !launchBeforeTask.value
)
const launchModeHint = computed(() => gameEnabled.value && !launchBeforeTask.value)
const accountSwitchDisabled = computed(
  () => disabled.value || !gameEnabled.value || !launchBeforeTask.value
)
const launchBubble = computed(() => t('script.launch.' + launchMode.value))

const nameDraft = ref('')
const argumentsDraft = ref('')
/** AntD InputNumber 的 v-model 值域是 string | number，清空态用 undefined 表示。 */
const waitTimeDraft = ref<number | string | undefined>(undefined)
const limitDrafts = reactive<Record<string, number | string | undefined>>({})

function syncDrafts() {
  nameDraft.value = String(config.value.Info?.Name || '')
  argumentsDraft.value = String(config.value.Game?.Arguments || '')
  const waitTime = config.value.Game?.WaitTime
  waitTimeDraft.value = typeof waitTime === 'number' ? waitTime : undefined
  for (const field of runLimits) {
    const val = config.value.Run?.[field]
    limitDrafts[field] = typeof val === 'number' ? val : undefined
  }
}

watch([config, () => panel.configRevision.value], syncDrafts, { immediate: true })

function saveField(group: string, field: string, value: PluginPanelValue) {
  if (value === config.value[group]?.[field]) return Promise.resolve()
  return run(async () => {
    const saved = await panel.saveConfig([{ group, field, value }], 'commit')
    if (!saved.ok) throw new Error(saved.message || t('common.saveFailed'))
    panel.notify('success', t('common.saved'))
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

function commitLimit(field: string) {
  const raw = limitDrafts[field]
  const next =
    typeof raw === 'number' ? raw : typeof raw === 'string' && raw.trim() ? Number(raw) : NaN
  const min = runLimitMin[field]
  if (!Number.isFinite(next) || next < min || next > 9999) {
    const current = config.value.Run?.[field]
    limitDrafts[field] = typeof current === 'number' ? current : undefined
    return Promise.resolve()
  }
  return saveField('Run', field, next)
}

function chooseRoot() {
  return run(async () => {
    const { path: picked } = await panel.pickPath({ mode: 'folder', defaultPath: rootPath.value || undefined })
    if (!picked) return
    const revision = panel.configRevision.value
    const layout = await requestEditor<RootLayout>(panel, 'PUT', '/root', { rootPath: picked })
    if (revision === panel.configRevision.value) selectedRoot.value = layout
    panel.notify('success', t('common.saved'))
  })
}

function chooseLauncher() {
  return run(async () => {
    const { path: picked } = await panel.pickPath({
      mode: 'file',
      defaultPath: launcherPath.value || undefined,
      filters: [{ name: t('script.executableFilter'), extensions: ['exe'] }],
    })
    if (!picked) return
    const normalized = picked.replace(/\\/g, '/')
    if (!normalized.toLowerCase().endsWith('.exe') || normalized.toLowerCase().endsWith(`/${CLIENT_EXE}`)) {
      await panel.confirm({ message: t('script.launcherInvalid', { client: CLIENT_EXE }), danger: true })
      return
    }
    const saved = await panel.saveConfig([
      { group: 'Game', field: 'Path', value: picked },
      { group: 'Game', field: 'Type', value: 'Client' },
    ], 'commit')
    if (!saved.ok) throw new Error(saved.message || t('common.saveFailed'))
    panel.notify('success', t('common.saved'))
  })
}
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
        <a-col :xs="24" :md="8">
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
        <a-col :xs="24" :md="16">
          <a-form-item
            :validate-status="fieldError('Info', 'RootPath') ? 'error' : undefined"
            :help="fieldError('Info', 'RootPath') || t('script.rootHint')"
          >
            <template #label>
              <FieldLabelWithHint
                :text="t('config.Info.RootPath')"
                :hint="t('script.rootHint')"
                variant="form"
              />
            </template>
            <a-input-group compact class="oknte-path-group">
              <a-input
                size="large"
                readonly
                :value="rootPath"
                :placeholder="t('script.noRoot')"
              />
              <a-button
                size="large"
                class="oknte-path-btn"
                :disabled="disabled"
                :loading="working"
                @click="chooseRoot"
              >
                <template #icon><FolderOpenOutlined /></template>
                {{ t('script.chooseRoot') }}
              </a-button>
            </a-input-group>
          </a-form-item>
        </a-col>
      </a-row>

      <a-descriptions
        v-if="rootPath"
        bordered
        size="small"
        :column="{ xs: 1, md: 2 }"
        class="oknte-derived-paths"
      >
        <a-descriptions-item
          v-for="field in derivedFields"
          :key="field"
          :label="t('config.Script.' + field)"
        >
          <span class="oknte-derived-value">
            {{
              field === 'ConfigPathMode'
                ? t('config.Script.ConfigPathMode.options.' + String(scriptPaths?.[field] ?? ''))
                : String(scriptPaths?.[field] ?? '')
            }}
          </span>
        </a-descriptions-item>
      </a-descriptions>
    </SectionCard>

    <SectionCard variant="plain" :title="t('script.game')">
      <a-row :gutter="[16, 16]" class="oknte-switch-grid">
        <a-col :xs="24" :sm="12" :lg="8">
          <SwitchTile
            :title="t('config.Game.Enabled')"
            :checked="gameEnabled"
            :disabled="disabled"
            @change="(checked: boolean) => saveField('Game', 'Enabled', checked)"
          />
        </a-col>
        <a-col :xs="24" :sm="12" :lg="8">
          <SwitchTile
            :title="t('config.Game.LaunchBeforeTask')"
            :description="gameEnabled ? undefined : t('script.enableGameFirst')"
            :checked="launchBeforeTask"
            :disabled="disabled || !gameEnabled"
            @change="(checked: boolean) => saveField('Game', 'LaunchBeforeTask', checked)"
          />
        </a-col>
        <a-col :xs="24" :sm="12" :lg="8">
          <SwitchTile
            :title="t('config.Game.CloseOnFinish')"
            :checked="config.Game?.CloseOnFinish === true"
            :disabled="disabled"
            @change="(checked: boolean) => saveField('Game', 'CloseOnFinish', checked)"
          />
        </a-col>
        <a-col :xs="24" :sm="12" :lg="8">
          <SwitchTile
            :title="t('config.Game.AccountSwitch')"
            :description="accountSwitchDisabled ? t('script.accountSwitchHint') : undefined"
            :checked="config.Game?.AccountSwitch === true"
            :disabled="accountSwitchDisabled"
            @change="(checked: boolean) => saveField('Game', 'AccountSwitch', checked)"
          />
        </a-col>
      </a-row>

      <a-row :gutter="24">
        <a-col :xs="24" :md="12">
          <a-form-item
            :validate-status="fieldError('Game', 'LaunchMode') ? 'error' : undefined"
            :help="fieldError('Game', 'LaunchMode')"
          >
            <template #label>
              <div class="oknte-launch-label">
                <FieldLabelWithHint :text="t('config.Game.LaunchMode')" variant="form" />
                <a-radio-group
                  :value="launchMode"
                  size="small"
                  button-style="solid"
                  :disabled="launchModeDisabled"
                  @change="
                    (event: { target: { value: string } }) =>
                      saveField('Game', 'LaunchMode', String(event.target.value))
                  "
                >
                  <a-radio-button value="Autoplay">
                    {{ t('config.Game.LaunchMode.options.Autoplay') }}
                  </a-radio-button>
                  <a-radio-button value="LauncherUi">
                    {{ t('config.Game.LaunchMode.options.LauncherUi') }}
                  </a-radio-button>
                </a-radio-group>
              </div>
            </template>
            <a-input-group compact class="oknte-path-group">
              <a-input
                size="large"
                readonly
                :value="launcherPath"
                :placeholder="t('script.noLauncher')"
              />
              <a-button
                size="large"
                class="oknte-path-btn"
                :disabled="disabled || !gameEnabled"
                :loading="working"
                @click="chooseLauncher"
              >
                <template #icon><FolderOpenOutlined /></template>
                {{ t('script.chooseLauncher') }}
              </a-button>
            </a-input-group>
            <p class="oknte-field-hint">{{ t('script.launcherHint', { client: CLIENT_EXE }) }}</p>
            <p v-if="launchModeHint" class="oknte-field-hint">
              {{ t('script.launchModeNeedsLaunchBeforeTask') }}
            </p>
          </a-form-item>
        </a-col>
        <a-col :xs="24" :sm="12" :md="6">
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
        <a-col :xs="24" :sm="12" :md="6">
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

      <a-alert class="oknte-launch-bubble" type="info" show-icon :message="launchBubble" />
    </SectionCard>

    <SectionCard variant="plain" :title="t('script.limits')">
      <a-row :gutter="24">
        <a-col v-for="field in runLimits" :key="field" :xs="24" :sm="12" :lg="6">
          <a-form-item
            :validate-status="fieldError('Run', field) ? 'error' : undefined"
            :help="fieldError('Run', field)"
          >
            <template #label>
              <FieldLabelWithHint
                :text="t('config.Run.' + field)"
                :hint="t('script.limitHint.' + field)"
                variant="form"
              />
            </template>
            <a-input-number
              v-model:value="limitDrafts[field]"
              size="large"
              :min="runLimitMin[field]"
              :max="9999"
              :precision="0"
              :disabled="disabled"
              style="width: 100%"
              @blur="commitLimit(field)"
              @press-enter="commitLimit(field)"
            />
          </a-form-item>
        </a-col>
      </a-row>
    </SectionCard>
  </a-form>
</template>

<style scoped>
.oknte-launch-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
}

.oknte-launch-bubble {
  margin: 8px 0 0;
}

.oknte-field-hint {
  margin: 6px 0 0;
}
</style>
