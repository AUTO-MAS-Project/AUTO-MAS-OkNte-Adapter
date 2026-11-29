<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { usePanel, input, selection, type ConfigValue } from './bridge'

const panel = usePanel()
const { t, config, disabled, error, status } = panel
const launchMode = computed(() => config.value.Game?.LaunchMode ?? 'Autoplay')
const limits = ['HardTimeLimit', 'ProxyTimesLimit', 'RunTimeLimit', 'RunTimesLimit']
const textFields = [
  'Arguments', 'ScriptPath', 'ConfigPath', 'LogPath', 'LogPathFormat',
  'LogTimeFormat', 'SuccessLog', 'ErrorLog', 'TrackProcessName',
  'TrackProcessExe', 'TrackProcessCmdline',
]
const scriptOptions = {
  ConfigPathMode: ['File', 'Folder'],
  SuccessLogMode: ['Split', 'Regex'],
  ErrorLogMode: ['Split', 'Regex'],
  UpdateConfigMode: ['Never', 'Success', 'Failure', 'Always'],
}
const gameSwitches = ['Enabled', 'LaunchBeforeTask', 'AccountSwitch', 'CloseOnFinish', 'IfForceClose']
const nullablePaths = ['ScriptPath', 'ConfigPath', 'LogPath']

function save(group: string, field: string, value: ConfigValue, control?: HTMLInputElement | HTMLSelectElement) {
  if (control instanceof HTMLInputElement && !control.reportValidity()) return
  void panel.run(async () => {
    await panel.saveField(group, field, value)
    status.value = t('common.saved')
  }).then(() => {
    if (!control || !error.value) return
    const current = panel.value(group, field)
    if (control instanceof HTMLInputElement && control.type === 'checkbox') {
      control.checked = Boolean(current)
    } else {
      control.value = String(current ?? '')
    }
  })
}

function chooseRoot() {
  void panel.run(async () => {
    const path = await panel.pickPath('folder', String(panel.value('Info', 'RootPath') ?? '') || undefined)
    if (!path) return
    const derived = await panel.editor<{
      rootPath: string; scriptPath: string; configPath: string; logPath: string; configPathMode: string
    }>('PUT', '/root', { rootPath: path })
    config.value = {
      ...config.value,
      Info: { ...config.value.Info, RootPath: derived.rootPath },
      Script: {
        ...config.value.Script, ScriptPath: derived.scriptPath, ConfigPath: derived.configPath,
        LogPath: derived.logPath, ConfigPathMode: derived.configPathMode,
      },
    }
    status.value = t('common.saved')
  })
}

onMounted(() => void panel.run(panel.initialize))
</script>

<template>
  <div class="stack">
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="status" role="status">{{ status }}</p>
    <fieldset :disabled="disabled" class="stack">
      <legend>{{ t('script.installation') }}</legend>
      <label>
        {{ t('config.Info.Name') }}
        <input required :value="config.Info?.Name" @change="save('Info', 'Name', input($event).value, input($event))" />
      </label>
      <div class="actions">
        <button type="button" @click="chooseRoot">{{ t('script.chooseRoot') }}</button>
        <span>{{ config.Info?.RootPath || t('script.noRoot') }}</span>
      </div>
      <dl v-if="config.Info?.RootPath" class="grid">
        <div v-for="field in ['ScriptPath', 'ConfigPath', 'LogPath', 'ConfigPathMode']" :key="field">
          <dt>{{ t('config.Script.' + field) }}</dt>
          <dd>{{ field === 'ConfigPathMode' ? t('config.Script.ConfigPathMode.options.' + config.Script?.[field]) : config.Script?.[field] }}</dd>
        </div>
      </dl>
    </fieldset>

    <fieldset :disabled="disabled" class="stack">
      <legend>{{ t('script.game') }}</legend>
      <div class="grid">
        <label v-for="field in gameSwitches" :key="field" class="inline">
          <input type="checkbox" :checked="Boolean(config.Game?.[field])"
            @change="save('Game', field, input($event).checked, input($event))" />
          {{ t('config.Game.' + field) }}
        </label>
      </div>
      <label>
        {{ t('config.Game.LaunchMode') }}
        <select :value="launchMode"
          @change="save('Game', 'LaunchMode', selection($event).value, selection($event))">
          <option v-for="mode in ['Autoplay', 'LauncherUi']" :key="mode" :value="mode">
            {{ t('config.Game.LaunchMode.options.' + mode) }}
          </option>
        </select>
      </label>
      <p class="field-hint">{{ t('script.launch.' + launchMode) }}</p>
    </fieldset>

    <fieldset :disabled="disabled" class="grid">
      <legend>{{ t('script.limits') }}</legend>
      <label v-for="field in limits" :key="field">
        {{ t('config.Run.' + field) }}
        <input type="number" required :min="field === 'ProxyTimesLimit' ? 0 : 1" max="9999"
          :value="config.Run?.[field]" @change="save('Run', field, input($event).valueAsNumber, input($event))" />
      </label>
    </fieldset>

    <details class="section">
      <summary>{{ t('script.advanced') }}</summary>
      <fieldset :disabled="disabled" class="grid">
        <label v-for="field in textFields" :key="field">
          {{ t('config.Script.' + field) }}
          <input :value="config.Script?.[field] ?? ''"
            @change="save('Script', field, input($event).value || (nullablePaths.includes(field) ? null : ''), input($event))" />
        </label>
        <label v-for="(options, field) in scriptOptions" :key="field">
          {{ t('config.Script.' + field) }}
          <select :value="config.Script?.[field]"
            @change="save('Script', field, selection($event).value, selection($event))">
            <option v-for="option in options" :key="option" :value="option">
              {{ t('config.Script.' + field + '.options.' + option) }}
            </option>
          </select>
        </label>
        <label v-for="field in ['LogTimeStart', 'LogTimeEnd']" :key="field">
          {{ t('config.Script.' + field) }}
          <input type="number" required min="1" max="9999" :value="config.Script?.[field]"
            @change="save('Script', field, input($event).valueAsNumber, input($event))" />
        </label>
        <label class="inline">
          <input type="checkbox" :checked="Boolean(config.Script?.IfTrackProcess)"
            @change="save('Script', 'IfTrackProcess', input($event).checked, input($event))" />
          {{ t('config.Script.IfTrackProcess') }}
        </label>
      </fieldset>
    </details>
  </div>
</template>
