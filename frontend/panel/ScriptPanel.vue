<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { FolderOpenOutlined } from '@ant-design/icons-vue'
import { SectionCard, SwitchTile } from '@auto-mas/ui'
import { usePanel, type ConfigValue, type HostPluginPanelContext } from './bridge'

const props = defineProps<{ panel: HostPluginPanelContext }>()
const panel = usePanel(props.panel)
const { t, config, disabled, working, error } = panel

const launchMode = computed(() => String(config.value.Game?.LaunchMode ?? 'Autoplay'))
const limits = ['HardTimeLimit', 'ProxyTimesLimit', 'RunTimeLimit', 'RunTimesLimit'] as const
const textFields = [
  'Arguments',
  'ScriptPath',
  'ConfigPath',
  'LogPath',
  'LogPathFormat',
  'LogTimeFormat',
  'SuccessLog',
  'ErrorLog',
  'TrackProcessName',
  'TrackProcessExe',
  'TrackProcessCmdline',
] as const
const scriptOptions = {
  ConfigPathMode: ['File', 'Folder'],
  SuccessLogMode: ['Split', 'Regex'],
  ErrorLogMode: ['Split', 'Regex'],
  UpdateConfigMode: ['Never', 'Success', 'Failure', 'Always'],
} as const
const gameSwitches = [
  'Enabled',
  'LaunchBeforeTask',
  'AccountSwitch',
  'CloseOnFinish',
  'IfForceClose',
] as const
const derivedFields = ['ScriptPath', 'ConfigPath', 'LogPath', 'ConfigPathMode'] as const
const logTimeFields = ['LogTimeStart', 'LogTimeEnd'] as const
const nullablePaths = new Set<string>(['ScriptPath', 'ConfigPath', 'LogPath'])

const advancedCollapsed = ref(true)
const nameDraft = ref('')
const textDrafts = reactive<Record<string, string>>({})
const numberDrafts = reactive<Record<string, number | null>>({})

function syncDrafts() {
  nameDraft.value = String(config.value.Info?.Name ?? '')
  for (const field of textFields) {
    textDrafts[field] = String(config.value.Script?.[field] ?? '')
  }
  for (const field of limits) {
    const val = config.value.Run?.[field]
    numberDrafts[`Run.${field}`] = typeof val === 'number' ? val : null
  }
  for (const field of logTimeFields) {
    const val = config.value.Script?.[field]
    numberDrafts[`Script.${field}`] = typeof val === 'number' ? val : null
  }
}

watch(config, syncDrafts, { immediate: true })

function saveField(group: string, field: string, value: ConfigValue) {
  if (value === panel.value(group, field)) return
  return panel.run(async () => {
    await panel.saveField(group, field, value)
    panel.notify(t('common.saved'))
  }).then(() => {
    if (error.value) syncDrafts()
  })
}

function commitName() {
  const next = nameDraft.value
  if (!next.trim()) {
    nameDraft.value = String(config.value.Info?.Name ?? '')
    return
  }
  return saveField('Info', 'Name', next)
}

function commitText(field: string) {
  const raw = textDrafts[field] ?? ''
  const next = raw || (nullablePaths.has(field) ? null : '')
  return saveField('Script', field, next)
}

function commitNumber(group: 'Run' | 'Script', field: string, min: number) {
  const key = `${group}.${field}`
  const next = numberDrafts[key]
  if (next === null || !Number.isFinite(next) || next < min || next > 9999) {
    const current = panel.value(group, field)
    numberDrafts[key] = typeof current === 'number' ? current : null
    return
  }
  return saveField(group, field, next)
}

function chooseRoot() {
  return panel.run(async () => {
    const path = await panel.pickPath(
      'folder',
      String(panel.value('Info', 'RootPath') ?? '') || undefined
    )
    if (!path) return
    const derived = await panel.editor<{
      rootPath: string
      scriptPath: string
      configPath: string
      logPath: string
      configPathMode: string
    }>('PUT', '/root', { rootPath: path })
    panel.patchLocalConfig({
      Info: { RootPath: derived.rootPath },
      Script: {
        ScriptPath: derived.scriptPath,
        ConfigPath: derived.configPath,
        LogPath: derived.logPath,
        ConfigPathMode: derived.configPathMode,
      },
    })
    panel.notify(t('common.saved'))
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
            :validate-status="panel.fieldError('Info', 'Name') ? 'error' : undefined"
            :help="panel.fieldError('Info', 'Name')"
          >
            <template #label>
              <span class="oknte-form-label">{{ t('config.Info.Name') }}</span>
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
            :validate-status="panel.fieldError('Info', 'RootPath') ? 'error' : undefined"
            :help="panel.fieldError('Info', 'RootPath')"
          >
            <template #label>
              <span class="oknte-form-label">{{ t('config.Info.RootPath') }}</span>
            </template>
            <a-input-group compact class="oknte-path-group">
              <a-input
                size="large"
                readonly
                :value="String(config.Info?.RootPath ?? '')"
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
        v-if="config.Info?.RootPath"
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
                ? t('config.Script.ConfigPathMode.options.' + config.Script?.[field])
                : config.Script?.[field]
            }}
          </span>
        </a-descriptions-item>
      </a-descriptions>
    </SectionCard>

    <SectionCard variant="plain" :title="t('script.game')">
      <a-row :gutter="[16, 16]" class="oknte-switch-grid">
        <a-col v-for="field in gameSwitches" :key="field" :xs="24" :sm="12" :lg="8">
          <SwitchTile
            :title="t('config.Game.' + field)"
            :checked="Boolean(config.Game?.[field])"
            :disabled="disabled"
            @change="(checked: boolean) => saveField('Game', field, checked)"
          />
        </a-col>
      </a-row>

      <a-row :gutter="24">
        <a-col :xs="24" :md="12">
          <a-form-item
            :validate-status="panel.fieldError('Game', 'LaunchMode') ? 'error' : undefined"
            :help="panel.fieldError('Game', 'LaunchMode')"
            :extra="t('script.launch.' + launchMode)"
          >
            <template #label>
              <span class="oknte-form-label">{{ t('config.Game.LaunchMode') }}</span>
            </template>
            <a-select
              size="large"
              :value="launchMode"
              :disabled="disabled"
              style="width: 100%"
              @change="(val: unknown) => saveField('Game', 'LaunchMode', String(val))"
            >
              <a-select-option v-for="mode in ['Autoplay', 'LauncherUi']" :key="mode" :value="mode">
                {{ t('config.Game.LaunchMode.options.' + mode) }}
              </a-select-option>
            </a-select>
          </a-form-item>
        </a-col>
      </a-row>
    </SectionCard>

    <SectionCard variant="plain" :title="t('script.limits')">
      <a-row :gutter="24">
        <a-col v-for="field in limits" :key="field" :xs="24" :sm="12" :lg="6">
          <a-form-item
            :validate-status="panel.fieldError('Run', field) ? 'error' : undefined"
            :help="panel.fieldError('Run', field)"
          >
            <template #label>
              <span class="oknte-form-label">{{ t('config.Run.' + field) }}</span>
            </template>
            <a-input-number
              v-model:value="numberDrafts[`Run.${field}`]"
              size="large"
              :min="field === 'ProxyTimesLimit' ? 0 : 1"
              :max="9999"
              :precision="0"
              :disabled="disabled"
              style="width: 100%"
              @blur="commitNumber('Run', field, field === 'ProxyTimesLimit' ? 0 : 1)"
              @press-enter="commitNumber('Run', field, field === 'ProxyTimesLimit' ? 0 : 1)"
            />
          </a-form-item>
        </a-col>
      </a-row>
    </SectionCard>

    <SectionCard
      v-model:collapsed="advancedCollapsed"
      variant="plain"
      :title="t('script.advanced')"
      collapsible
    >
      <a-row :gutter="24">
        <a-col v-for="field in textFields" :key="field" :xs="24" :md="12">
          <a-form-item
            :validate-status="panel.fieldError('Script', field) ? 'error' : undefined"
            :help="panel.fieldError('Script', field)"
          >
            <template #label>
              <span class="oknte-form-label">{{ t('config.Script.' + field) }}</span>
            </template>
            <a-input
              v-model:value="textDrafts[field]"
              size="large"
              allow-clear
              :disabled="disabled"
              @blur="commitText(field)"
              @press-enter="commitText(field)"
            />
          </a-form-item>
        </a-col>

        <a-col v-for="(options, field) in scriptOptions" :key="field" :xs="24" :md="12">
          <a-form-item
            :validate-status="panel.fieldError('Script', field) ? 'error' : undefined"
            :help="panel.fieldError('Script', field)"
          >
            <template #label>
              <span class="oknte-form-label">{{ t('config.Script.' + field) }}</span>
            </template>
            <a-select
              size="large"
              :value="config.Script?.[field] ? String(config.Script[field]) : undefined"
              :disabled="disabled"
              style="width: 100%"
              @change="(val: unknown) => saveField('Script', field, String(val))"
            >
              <a-select-option v-for="option in options" :key="option" :value="option">
                {{ t('config.Script.' + field + '.options.' + option) }}
              </a-select-option>
            </a-select>
          </a-form-item>
        </a-col>

        <a-col v-for="field in logTimeFields" :key="field" :xs="24" :md="12">
          <a-form-item
            :validate-status="panel.fieldError('Script', field) ? 'error' : undefined"
            :help="panel.fieldError('Script', field)"
          >
            <template #label>
              <span class="oknte-form-label">{{ t('config.Script.' + field) }}</span>
            </template>
            <a-input-number
              v-model:value="numberDrafts[`Script.${field}`]"
              size="large"
              :min="1"
              :max="9999"
              :precision="0"
              :disabled="disabled"
              style="width: 100%"
              @blur="commitNumber('Script', field, 1)"
              @press-enter="commitNumber('Script', field, 1)"
            />
          </a-form-item>
        </a-col>

        <a-col :xs="24" :md="12">
          <SwitchTile
            :title="t('config.Script.IfTrackProcess')"
            :checked="Boolean(config.Script?.IfTrackProcess)"
            :disabled="disabled"
            @change="(checked: boolean) => saveField('Script', 'IfTrackProcess', checked)"
          />
        </a-col>
      </a-row>
    </SectionCard>
  </a-form>
</template>
