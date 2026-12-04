<script setup lang="ts">
import { computed, onMounted, provide, ref, shallowRef, watch } from 'vue'
import {
  ArrowLeftOutlined,
  ReloadOutlined,
  SaveOutlined,
  UndoOutlined,
} from '@ant-design/icons-vue'
import { SectionCard } from '@auto-mas/ui'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { requestEditor } from '../../shared/editorRequests'
import { translateEditorLabel } from '../../shared/editorLabels'
import { createOperationFeedback, operationFeedbackKey } from '../../shared/operationFeedback'
import type { ConfigField } from '../../shared/configTypes'
import ConfigEditor from '../user/ConfigEditor.vue'
import type { EditorDetail } from '../user/editorTypes'
import { useEditorDraft } from '../../shared/editorDraft'
import WeeklyCell from './WeeklyCell.vue'
import {
  CONFIGS_FILE,
  ROUTINE_FILE,
  activityOf,
  anomalyTask,
  fileGroup,
  isObject,
  materialFieldName,
  planConfigs,
  setActivity,
  setTaskField,
  setWeekly,
  staminaValue,
  type PlanConfigs,
} from './planDays'

type Overview = { mode: string; rotateDays: number; slots: string[]; currentSlot: string }
type Slot = EditorDetail & { day: string; referenceScriptId: string | null }

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const config = panel.values
const t = (key: string, params?: Record<string, string | number>) => translateEditorLabel(panel, key, params)
const feedback = createOperationFeedback(panel.notify)
provide(operationFeedbackKey, feedback)
const { working, error, run } = feedback
const disabled = computed(() => panel.locked.value || panel.busy.value || working.value)

const overview = shallowRef<Overview>()
const slot = shallowRef<Slot>()
const savedSlots = ref<Record<string, PlanConfigs>>({})
watch(panel.configRevision, () => {
  savedSlots.value = {}
})
const draft = useEditorDraft()
const { changes, invalid, hasInvalid } = draft
const initial = ref('')
const dirty = computed(() => initial.value !== JSON.stringify(changes.value) || hasInvalid.value)
const planMode = computed(() =>
  JSON.stringify([config.value.Info?.Mode, config.value.Info?.RotateDays])
)
const loadedMode = ref('')
/** 空字符串表示周总览表；否则为正在详编的日期槽位。 */
const detailDay = ref('')

const COLUMNS = [
  { key: '体力任务', width: 152 },
  { key: '目标消耗体力', width: 112 },
  { key: '任务类型', width: 150 },
  { key: '具体奖励目标', width: 128 },
  { key: '材料序号', width: 100 },
  { key: '追猎目标', width: 128 },
] as const
const NUMBER_COLUMNS = new Set<string>(['目标消耗体力', '材料序号'])
const ANOMALY_TASKS = ['daily_anomaly', 'daily_anomaly_hunter']

const files = computed(() => slot.value?.files ?? [])
const catalogReady = computed(() => files.value.length > 0)
const detail = computed(() => folderFields(CONFIGS_FILE))
const routineDefinitions = computed(() => {
  const field = folderFields(ROUTINE_FILE).find(item => item.type === 'routine_items')
  return field?.itemDefinitions ?? []
})
const activityOptions = computed(() => [
  ...routineDefinitions.value
    .filter(item => ANOMALY_TASKS.includes(item.id))
    .map(item => ({ value: item.id, label: item.label, disabled: false })),
  { value: '__off', label: t('plan.off'), disabled: false },
])
const weeklyOptions = computed(
  () =>
    detail.value
      .find(field => field.name === 'anomaly_pilgrimage')
      ?.children?.find(field => field.name === '目标')
      ?.options?.map(option => String(option)) ?? []
)

function folderFields(filename: string): ConfigField[] {
  return files.value.find(file => file.filename === filename)?.fields ?? []
}

function taskFieldDefinition(task: string | undefined, name: string): ConfigField | undefined {
  if (!task) return undefined
  return detail.value.find(field => field.name === task)?.children?.find(field => field.name === name)
}

function dayLabel(day: string) {
  const ordinal = /^Day(\d+)$/.exec(day)?.[1]
  return ordinal ? t('plan.rotationDay', { number: ordinal }) : t('plan.day.' + day)
}

const pathFor = (day: string) => '/slots/' + encodeURIComponent(day)

function configsOf(day: string): PlanConfigs {
  return savedSlots.value[day] ?? planConfigs(config.value, day)
}

function isAnomalyColumn(column: string) {
  return column === '体力任务'
}

function valueOf(day: string, column: string): string | number | undefined {
  const current = configsOf(day)
  if (column === '体力任务') return staminaValue(current)
  const task = anomalyTask(current)
  if (!Object.keys(task).length) return undefined
  const raw = column === '材料序号' ? task[materialFieldName(task['任务类型'])] : task[column]
  return typeof raw === 'number' || typeof raw === 'string' ? raw : undefined
}

function fieldDisabled(day: string, column: string) {
  if (!catalogReady.value) return true
  if (column === '体力任务') return false
  const current = configsOf(day)
  if (staminaValue(current) === '__custom') return true
  const task = anomalyTask(current)
  if (!Object.keys(task).length) return true
  if (column === '目标消耗体力') return false
  const active = activityOf(current)
  if (column === '追猎目标') return active !== 'daily_anomaly_hunter'
  if (active === 'daily_anomaly_hunter') return true
  const anomaly = fileGroup(current, CONFIGS_FILE).daily_anomaly
  const kind = isObject(anomaly) ? anomaly['任务类型'] : undefined
  return column === '具体奖励目标'
    ? kind !== '经验与甲硬币'
    : !['异能升级材料', '弧盘突破材料', '空幕'].includes(String(kind))
}

function definitionOf(day: string, column: string) {
  const task = anomalyTask(configsOf(day))
  if (!Object.keys(task).length) return undefined
  const name = column === '材料序号' ? materialFieldName(task['任务类型']) : column
  return taskFieldDefinition(activityOf(configsOf(day)), name)
}

function numberOf(day: string, column: string): number | undefined {
  const value = valueOf(day, column)
  return typeof value === 'number' ? value : undefined
}

function textOf(day: string, column: string): string | undefined {
  const value = valueOf(day, column)
  return typeof value === 'string' ? value : undefined
}

function optionsOf(day: string, column: string) {
  if (column === '体力任务') {
    const custom = staminaValue(configsOf(day)) === '__custom'
    return custom
      ? [...activityOptions.value, { value: '__custom', label: t('plan.custom'), disabled: true }]
      : activityOptions.value
  }
  const task = anomalyTask(configsOf(day))
  const name = column === '材料序号' ? materialFieldName(task['任务类型']) : column
  const definition = taskFieldDefinition(activityOf(configsOf(day)), name)
  return (definition?.options ?? []).map(option => ({ value: String(option), label: String(option) }))
}

async function loadSlot(day: string) {
  const next = await requestEditor<Slot>(panel, 'GET', pathFor(day))
  slot.value = next
  draft.reset(next)
  initial.value = JSON.stringify(changes.value)
}

function requestedDay(next: Overview): string {
  const raw = panel.target.kind === 'plan' ? panel.target.day?.trim() : undefined
  if (!raw) return ''
  const day = /^\d+$/.test(raw) ? `Day${Number(raw)}` : raw
  return next.slots.includes(day) ? day : ''
}

async function loadOverview(refresh = false) {
  loadedMode.value = planMode.value
  const next = await requestEditor<Overview>(panel, 'GET')
  overview.value = next
  const requested = requestedDay(next)
  if (requested) {
    detailDay.value = requested
    await loadSlot(requested)
    return
  }
  if (!slot.value) {
    await loadSlot(next.currentSlot)
    return
  }
  const selected = next.slots.includes(slot.value.day) ? slot.value.day : next.currentSlot
  if (refresh || selected !== slot.value.day) {
    if (!dirty.value || (await panel.confirm({ message: t('plan.discardDraft'), danger: true })).confirmed) await loadSlot(selected)
  }
}

function openDetail(day: string) {
  return run(async () => {
    if (dirty.value && !(await panel.confirm({ message: t('plan.discardDraft'), danger: true })).confirmed) return
    await loadSlot(day)
    detailDay.value = day
  })
}

function closeDetail() {
  detailDay.value = ''
  draft.reset()
  initial.value = ''
}

/**
 * 单日覆写整份替换：写回 `/slots/{day}`（该端点直接落库计划表的 `Key.Configs`），
 * 并同步本地覆写让总览表立即回显新值。
 */
function persist(day: string, next: PlanConfigs) {
  return run(async () => {
    const revision = panel.configRevision.value
    const saved = await requestEditor<{ configs: PlanConfigs }>(panel, 'PUT', pathFor(day), { configs: next })
    if (revision === panel.configRevision.value) savedSlots.value[day] = saved.configs
    panel.notify('success', t('common.saved'))
    if (detailDay.value === day) await loadSlot(day)
  })
}

function editActivity(day: string, choice: unknown) {
  const value = String(choice)
  if (value === '__off' || value === '__custom') return
  return persist(day, setActivity(configsOf(day), value))
}

function editField(day: string, column: string, value: unknown) {
  if (value === null || value === undefined || value === '') return
  const current = configsOf(day)
  const task = anomalyTask(current)
  if (column === '材料序号') {
    return persist(day, setTaskField(current, materialFieldName(task['任务类型']), Number(value)))
  }
  if (column === '目标消耗体力') {
    return persist(day, setTaskField(current, column, Number(value)))
  }
  return persist(day, setTaskField(current, column, String(value)))
}

function editWeekly(day: string, targets: string[] | null) {
  return persist(day, setWeekly(configsOf(day), targets, day))
}

function save(reset = false) {
  return run(async () => {
    const current = slot.value
    if (!current || (reset && !(await panel.confirm({ message: t('plan.confirmReset'), danger: true })).confirmed)) return
    const revision = panel.configRevision.value
    const saved = await requestEditor<{ configs: PlanConfigs }>(panel, 'PUT', pathFor(current.day), {
      configs: reset ? {} : changes.value,
    })
    if (revision === panel.configRevision.value) savedSlots.value[current.day] = saved.configs
    if (reset) draft.reset()
    initial.value = JSON.stringify(changes.value)
    panel.notify('success', t('common.saved'))
    await loadSlot(current.day)
  })
}

watch([planMode, working], ([mode, busy]) => {
  if (!busy && loadedMode.value && mode !== loadedMode.value) void run(loadOverview)
})

onMounted(() => void run(() => loadOverview()))
</script>

<template>
  <a-form layout="vertical" class="oknte-panel">
    <a-alert v-if="error" type="error" show-icon closable :message="error" @close="error = ''" />

    <SectionCard v-if="!detailDay" variant="plain" :title="t('plan.weekly')">
      <template #actions>
        <a-space wrap>
          <a-tag v-if="overview" color="blue">
            {{ t('config.Info.Mode.options.' + overview.mode) }} ·
            {{ t('plan.currentSlot', { day: dayLabel(overview.currentSlot) }) }}
          </a-tag>
          <a-button
            size="small"
            :disabled="working"
            :loading="working"
            @click="run(() => loadOverview(true))"
          >
            <template #icon><ReloadOutlined /></template>
            {{ t('common.reload') }}
          </a-button>
        </a-space>
      </template>

      <a-spin v-if="!overview && working" />
      <div
        v-else-if="overview"
        class="oknte-plan-scroll"
        role="region"
        :aria-label="t('plan.weekly')"
        tabindex="0"
      >
        <table class="oknte-plan-table">
          <thead>
            <tr>
              <th scope="col" class="oknte-plan-day">{{ t('plan.date') }}</th>
              <th
                v-for="column in COLUMNS"
                :key="column.key"
                scope="col"
                :style="{ width: column.width + 'px' }"
              >
                {{ column.key }}
              </th>
              <th scope="col" class="oknte-plan-weekly">{{ t('plan.weeklyTarget') }}</th>
              <th scope="col" class="oknte-plan-detail">{{ t('plan.detail') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr
              v-for="day in overview.slots"
              :key="day"
              :class="{ 'oknte-plan-row-current': day === overview.currentSlot }"
            >
              <th scope="row">{{ dayLabel(day) }}</th>
              <td v-for="column in COLUMNS" :key="column.key">
                <a-input-number
                  v-if="NUMBER_COLUMNS.has(column.key)"
                  size="small"
                  class="oknte-plan-field"
                  :value="numberOf(day, column.key)"
                  :min="definitionOf(day, column.key)?.min ?? 0"
                  :max="definitionOf(day, column.key)?.max ?? undefined"
                  :placeholder="t('plan.inherit')"
                  :aria-label="`${dayLabel(day)} ${column.key}`"
                  :disabled="disabled || fieldDisabled(day, column.key)"
                  @change="(val: unknown) => editField(day, column.key, val)"
                />
                <a-select
                  v-else
                  size="small"
                  class="oknte-plan-field"
                  :value="textOf(day, column.key)"
                  :options="optionsOf(day, column.key)"
                  :placeholder="t('plan.inherit')"
                  :aria-label="`${dayLabel(day)} ${column.key}`"
                  :disabled="disabled || fieldDisabled(day, column.key)"
                  @change="
                    (val: unknown) =>
                      isAnomalyColumn(column.key)
                        ? editActivity(day, val)
                        : editField(day, column.key, val)
                  "
                />
              </td>
              <td>
                <WeeklyCell
                  :configs="configsOf(day)"
                  :options="weeklyOptions"
                  :label="`${dayLabel(day)} ${t('plan.weeklyTarget')}`"
                  :t="t"
                  :disabled="disabled || !weeklyOptions.length"
                  @save="targets => editWeekly(day, targets)"
                />
              </td>
              <td>
                <a-button type="link" size="small" :disabled="disabled" @click="openDetail(day)">
                  {{ t('plan.detail') }}
                </a-button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </SectionCard>

    <SectionCard
      v-else-if="slot"
      variant="plain"
      :title="t('plan.detailTitle', { day: dayLabel(slot.day) })"
      :subtitle="
        slot.referenceScriptId
          ? t('plan.reference', { script: String(slot.referenceScriptId) })
          : t('plan.defaultReference')
      "
    >
      <template #actions>
        <a-space wrap>
          <a-button size="small" :disabled="working" @click="closeDetail">
            <template #icon><ArrowLeftOutlined /></template>
            {{ t('plan.back') }}
          </a-button>
          <a-button
            danger
            :disabled="disabled || (!dirty && !Object.keys(changes).length)"
            :loading="working"
            @click="save(true)"
          >
            <template #icon><UndoOutlined /></template>
            {{ t('plan.reset') }}
          </a-button>
          <a-button
            type="primary"
            :disabled="disabled || !dirty || hasInvalid"
            :loading="working"
            @click="save()"
          >
            <template #icon><SaveOutlined /></template>
            {{ t('plan.save') }}
          </a-button>
        </a-space>
      </template>

      <a-alert type="info" show-icon :message="t('plan.inheritHint')" class="oknte-plan-hint" />

      <ConfigEditor
        :disabled="disabled"
        :key="slot.day"
        :panel="panel"
        :detail="slot"
        :changes="changes"
        :invalid="invalid"
        plan
        @change="draft.change"
        @inherit="draft.inherit"
        @invalid="draft.markInvalid"
      />

      <a-alert
        v-if="hasInvalid"
        type="error"
        show-icon
        :message="t('fields.invalidJson')"
        style="margin-top: 12px"
      />
    </SectionCard>
  </a-form>
</template>

<style scoped>
.oknte-plan-scroll {
  overflow-x: auto;
  border: 1px solid var(--ant-color-border-secondary);
  border-radius: 8px;
  background: var(--ant-color-bg-container);
}

.oknte-plan-table {
  width: 100%;
  border-collapse: collapse;
}

.oknte-plan-table :is(th, td) {
  padding: 8px 10px;
  border-bottom: 1px solid var(--ant-color-border-secondary);
  border-right: 1px solid var(--ant-color-border-secondary);
  text-align: center;
  vertical-align: middle;
}

.oknte-plan-table :is(th, td):last-child {
  border-right: none;
}

.oknte-plan-table tbody tr:last-child :is(th, td) {
  border-bottom: none;
}

.oknte-plan-table thead th,
.oknte-plan-table tbody th {
  background: var(--ant-color-fill-quaternary);
  color: var(--ant-color-text);
  font-size: 13px;
  font-weight: 600;
  white-space: nowrap;
}

.oknte-plan-day {
  width: 84px;
}

.oknte-plan-weekly {
  width: 260px;
}

.oknte-plan-detail {
  width: 96px;
}

.oknte-plan-row-current th {
  color: var(--ant-color-primary);
}

.oknte-plan-field {
  width: 100%;
  min-width: 0;
}
</style>
