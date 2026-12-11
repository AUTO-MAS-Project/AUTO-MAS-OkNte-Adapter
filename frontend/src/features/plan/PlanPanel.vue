<script setup lang="ts">
import { selectPopupProps } from '../../shared/selectProps'
import { computed, onBeforeUnmount, onMounted, provide, reactive, ref, shallowRef, watch } from 'vue'
import { ReloadOutlined } from '@ant-design/icons-vue'
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { requestEditor } from '../../shared/editorRequests'
import { translateEditorLabel } from '../../shared/editorLabels'
import { createOperationFeedback, operationFeedbackKey } from '../../shared/operationFeedback'
import type { ConfigField, JsonValue } from '../../shared/configTypes'
import PlanDetail from './PlanDetail.vue'
import type { EditorDetail } from '../user/editorTypes'
import { useEditorDraft } from '../../shared/editorDraft'
import { commitFocusedField, confirmDiscard, waitForSave } from '../../shared/panelLeave'
import { clearPendingPlanDraft, planDraftKey, readPendingPlanDraft, writePendingPlanDraft } from './pendingPlanDrafts'
import WeeklyCell from './WeeklyCell.vue'
import {
  ANOMALY_TASKS, CONFIGS_FILE, NUMBER_COLUMNS, PLAN_COLUMNS, ROUTINE_FILE,
  activityOf, hasWeeklyOverride, isPlanColumnDisabled, planColumnFieldName,
  planColumnValue, planConfigs, setActivity, setTaskField, setWeekly,
  staminaValue, withWeeklyDefaults, type PlanConfigs,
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
const draftKey = planDraftKey(panel.target)
const initial = ref('{}')
const dirty = computed(() => initial.value !== JSON.stringify(changes.value) || hasInvalid.value)
const savingDetail = ref(false)
let draftHydrated = false
let unmounted = false
let activePersist: Promise<boolean> | null = null
let persistFailed = false
const planMode = computed(() =>
  JSON.stringify([config.value.Info?.Mode, config.value.Info?.RotateDays])
)
const loadedMode = ref('')
/** 空字符串表示周总览表；否则为正在详编的日期槽位。 */
const detailDay = ref('')
const retry = shallowRef<() => unknown>()
const optionLabels = computed(() => slot.value?.optionLabels ?? {})
const columns = computed(() => [
  { key: 'day', title: t('plan.date'), width: 72 },
  ...PLAN_COLUMNS.map(({ key, label, width }) => ({ key, title: t('plan.columns.' + label), width })),
  { key: 'weekly', title: t('plan.weeklyTarget'), width: 220 },
  { key: 'detail', title: t('plan.detail'), width: 76 },
].map(column => ({ ...column, align: 'center' as const })))
const rows = computed(() => overview.value?.slots.map(day => ({ day })) ?? [])
const rowClassName = ({ day }: { day: string }) => day === overview.value?.currentSlot ? 'oknte-current-row' : ''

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

const valueOf = (day: string, column: string) => planColumnValue(configsOf(day), column)
const fieldDisabled = (day: string, column: string) => isPlanColumnDisabled(configsOf(day), column)
const definitionOf = (day: string, column: string) => {
  const current = configsOf(day)
  return taskFieldDefinition(activityOf(current), planColumnFieldName(current, column))
}
const numberOf = (day: string, column: string): number | undefined => {
  const value = valueOf(day, column)
  return typeof value === 'number' ? value : undefined
}
const textOf = (day: string, column: string): string | undefined => {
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
  const definition = definitionOf(day, column)
  return (definition?.options ?? []).map(option => ({ value: String(option), label: optionLabels.value[String(option)] ?? String(option) }))
}

async function loadSlot(day: string) {
  const next = await requestEditor<Slot>(panel, 'GET', pathFor(day))
  if (unmounted) return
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

function syncPendingPlanDraft() {
  if (detailDay.value && (dirty.value || savingDetail.value)) {
    writePendingPlanDraft(draftKey, { day: detailDay.value, changes: changes.value, invalid: invalid.value })
  } else {
    clearPendingPlanDraft(draftKey)
  }
}

function restorePendingForDay(day: string) {
  const pending = readPendingPlanDraft(draftKey)
  if (!pending || pending.day !== day) return
  changes.value = pending.changes
  invalid.value = pending.invalid
}

async function loadOverview(refresh = false) {
  const mode = planMode.value
  const next = await requestEditor<Overview>(panel, 'GET')
  if (unmounted) return
  loadedMode.value = mode
  overview.value = next
  for (const key of Object.keys(pendingNumbers)) delete pendingNumbers[key]
  if (!slot.value) {
    const requested = requestedDay(next)
    const pending = readPendingPlanDraft(draftKey)
    const initialDay = requested || (pending && next.slots.includes(pending.day) ? pending.day : '')
    await loadSlot(initialDay || next.currentSlot)
    if (unmounted) return
    detailDay.value = initialDay
    if (initialDay) restorePendingForDay(initialDay)
    draftHydrated = true
    return
  }
  const selected = next.slots.includes(slot.value.day) ? slot.value.day : next.currentSlot
  if (refresh || selected !== slot.value.day) {
    if (!dirty.value || (await panel.confirm({ message: t('plan.discardDraft'), danger: true })).confirmed) {
      clearPendingPlanDraft(draftKey)
      await loadSlot(selected)
    }
  }
}

function attempt(action: () => Promise<void>, retryAction: () => unknown = () => attempt(action)) {
  retry.value = retryAction
  return run(async () => {
    try {
      await action()
      retry.value = undefined
    } catch (cause) {
      if (unmounted) return
      throw cause
    }
  })
}

function openDetail(day: string) {
  return attempt(async () => {
    if (dirty.value && !(await panel.confirm({ message: t('plan.discardDraft'), danger: true })).confirmed) return
    await loadSlot(day)
    detailDay.value = day
    restorePendingForDay(day)
  })
}

async function closeDetail() {
  if (dirty.value && !(await panel.confirm({ message: t('plan.discardDraft'), danger: true })).confirmed) return
  retry.value = undefined
  error.value = ''
  detailDay.value = ''
  draft.reset()
  initial.value = '{}'
  clearPendingPlanDraft(draftKey)
}

/** 同一时刻只提交一份单日覆写，失败时可重试同一份数据。 */
function persist(day: string, next: PlanConfigs, notifySuccess = false, revision = panel.configRevision.value): Promise<boolean> {
  if (activePersist) return activePersist
  const isDetail = detailDay.value === day
  if (isDetail) savingDetail.value = true
  let succeeded = false
  activePersist = attempt(async () => {
    if (revision !== panel.configRevision.value) throw new Error(t('plan.reloadBeforeRetry'))
    const saved = await requestEditor<{ configs: PlanConfigs }>(panel, 'PUT', pathFor(day), { configs: next })
    if (unmounted) return
    if (revision === panel.configRevision.value) savedSlots.value[day] = saved.configs
    if (isDetail) {
      changes.value = saved.configs
      initial.value = JSON.stringify(saved.configs)
      if (!Object.keys(saved.configs).length) invalid.value = {}
      clearPendingPlanDraft(draftKey)
    }
    succeeded = true
    if (notifySuccess) panel.notify('success', t('common.saved'))
  }, () => persist(day, next, notifySuccess, revision)).then(() => {
    activePersist = null
    persistFailed = !succeeded
    if (isDetail) savingDetail.value = false
    if (isDetail && !succeeded && !unmounted) syncPendingPlanDraft()
    return succeeded
  })
  return activePersist
}

function editActivity(day: string, choice: unknown) {
  const value = String(choice)
  if (disabled.value || value === '__custom') return
  return persist(day, setActivity(configsOf(day), value))
}

const pendingNumbers = reactive<Record<string, number | string | null | undefined>>({})
function numberDraftOf(day: string, column: string): number | string | undefined {
  const key = day + ':' + column
  if (key in pendingNumbers) {
    const draftValue = pendingNumbers[key]
    return draftValue === null ? undefined : draftValue
  }
  return numberOf(day, column)
}
function stageNumber(day: string, column: string, value: number | string | null) {
  pendingNumbers[day + ':' + column] = value
}
function commitNumber(day: string, column: string) {
  const key = day + ':' + column
  if (!(key in pendingNumbers)) return
  const value = pendingNumbers[key]
  delete pendingNumbers[key]
  return editField(day, column, value)
}

function editField(day: string, column: string, value: unknown) {
  if (value === null || value === undefined || value === '' || disabled.value) return
  if (NUMBER_COLUMNS.has(column) && !Number.isFinite(Number(value))) return
  if (valueOf(day, column) === (NUMBER_COLUMNS.has(column) ? Number(value) : String(value))) return
  const current = configsOf(day)
  const fieldName = planColumnFieldName(current, column)
  return persist(day, setTaskField(current, fieldName, NUMBER_COLUMNS.has(column) ? Number(value) : String(value)))
}

function editWeekly(day: string, targets: string[] | null) {
  if (disabled.value) return Promise.resolve(false)
  return persist(day, setWeekly(configsOf(day), targets, day))
}

function saveDetail() {
  const day = detailDay.value
  if (!day || working.value || hasInvalid.value || !dirty.value) return
  const before = configsOf(day)
  const next = changes.value
  void persist(day, !hasWeeklyOverride(before) && hasWeeklyOverride(next)
    ? withWeeklyDefaults(next, day) : next)
}
function updateOverride(file: string, path: string[], value: JsonValue) {
  draftHydrated = true
  draft.markInvalid(file, path)
  draft.change(file, path, value)
  syncPendingPlanDraft()
  saveDetail()
}
function inheritOverride(file: string, path: string[]) {
  draftHydrated = true
  draft.inherit(file, path)
  syncPendingPlanDraft()
  saveDetail()
}
function markInvalid(file: string, path: string[], text?: string) {
  draftHydrated = true
  draft.markInvalid(file, path, text)
  syncPendingPlanDraft()
  if (text === undefined) saveDetail()
}
async function resetDay() {
  if (!(await panel.confirm({ message: t('plan.confirmReset'), danger: true })).confirmed) return
  if (detailDay.value && !disabled.value) await persist(detailDay.value, {}, true)
}

function handleBeforeUnload(event: BeforeUnloadEvent) {
  if (detailDay.value && (dirty.value || savingDetail.value)) {
    event.preventDefault()
    event.returnValue = ''
  }
}

watch([planMode, working], ([mode, busy]) => {
  if (!busy && !error.value && loadedMode.value && mode !== loadedMode.value) void attempt(loadOverview)
})

const stopBeforeLeave = panel.registerBeforeLeave?.(async context => {
  await commitFocusedField()
  await waitForSave(activePersist, context.signal)
  if (!context.signal.aborted && detailDay.value && dirty.value && !hasInvalid.value && !error.value && !disabled.value) {
    saveDetail()
    await waitForSave(activePersist, context.signal)
  }
  if (context.signal.aborted) {
    if (draftHydrated && (dirty.value || savingDetail.value)) syncPendingPlanDraft()
    return false
  }
  if (!dirty.value && !savingDetail.value && !(persistFailed && error.value)) return true
  if (!await confirmDiscard(context, t('plan.discardDraft'))) return false
  clearPendingPlanDraft(draftKey)
  draft.reset()
  initial.value = '{}'
  return true
})

onBeforeUnmount(() => {
  unmounted = true
  window.removeEventListener('beforeunload', handleBeforeUnload)
  stopBeforeLeave?.()
  if (draftHydrated && detailDay.value && (dirty.value || savingDetail.value)) {
    syncPendingPlanDraft()
    panel.notify('warning', t('plan.leftUnsaved'))
  }
})

onMounted(() => {
  window.addEventListener('beforeunload', handleBeforeUnload)
  void attempt(loadOverview)
})
</script>

<template>
  <a-form layout="vertical" class="oknte-panel">
    <a-alert v-if="error" type="error" show-icon :message="error">
      <template #action>
        <a-button v-if="retry" size="small" :loading="working" @click="retry()">{{ t('common.retry') }}</a-button>
      </template>
    </a-alert>
    <a-alert
      v-if="detailDay && dirty && !working && !error"
      type="warning"
      show-icon
      :message="t('plan.restoredUnsaved')"
    >
      <template #action>
        <a-button type="primary" size="small" :disabled="disabled || hasInvalid" @click="saveDetail">
          {{ t('common.retry') }}
        </a-button>
      </template>
    </a-alert>

    <template v-if="!detailDay || !slot">
      <div class="oknte-plan-toolbar">
        <a-tag v-if="overview" color="blue">{{ t('plan.currentSlot', { day: dayLabel(overview.currentSlot) }) }}</a-tag>
        <a-button size="small" :loading="working" :disabled="disabled" @click="attempt(() => loadOverview(true))">
          <template #icon><ReloadOutlined /></template>
          {{ t('common.reload') }}
        </a-button>
      </div>
      <a-table
        v-if="overview"
        class="oknte-plan-table"
        size="small"
        table-layout="fixed"
        bordered
        :pagination="false"
        :scroll="{ x: 1048 }"
        :columns="columns"
        :data-source="rows"
        :loading="working && !catalogReady"
        :row-class-name="rowClassName"
        row-key="day"
      >
        <template #bodyCell="{ column: { key, title }, record: { day } }">
          <strong v-if="key === 'day'" class="oknte-day">{{ dayLabel(day) }}</strong>
          <div v-else-if="key === 'weekly'" class="oknte-plan-cell">
            <WeeklyCell
              :configs="configsOf(day)"
              :options="weeklyOptions"
              :labels="optionLabels"
              :label="dayLabel(day) + ' ' + t('plan.weeklyTarget')"
              :t="t"
              :disabled="disabled || !weeklyOptions.length"
              :save="targets => editWeekly(day, targets)"
            />
          </div>
          <a-button v-else-if="key === 'detail'" type="link" size="small"
            :disabled="disabled" @click="openDetail(day)">
            {{ t('plan.detail') }}
          </a-button>
          <span v-else-if="fieldDisabled(day, key)" class="not-applicable">—</span>
          <div v-else class="oknte-plan-cell">
            <a-input-number
              v-if="NUMBER_COLUMNS.has(key)"
              size="small"
              :bordered="false"
              class="oknte-plan-field"
              :value="numberDraftOf(day, key)"
              :min="definitionOf(day, key)?.min ?? 0"
              :max="definitionOf(day, key)?.max ?? undefined"
              :placeholder="t('plan.inherit')"
              :aria-label="`${dayLabel(day)} ${title}`"
              :disabled="disabled || !catalogReady"
              @change="(value: number | string | null) => stageNumber(day, key, value)"
              @blur="commitNumber(day, key)"
              @press-enter="commitNumber(day, key)"
            />
            <a-select
              v-bind="selectPopupProps"
              v-else
              size="small"
              :bordered="false"
              class="oknte-plan-field"
              :value="textOf(day, key)"
              :options="optionsOf(day, key)"
              :placeholder="t('plan.inherit')"
              :aria-label="`${dayLabel(day)} ${title}`"
              :disabled="disabled || !catalogReady"
              @change="
                (val: unknown) =>
                  isAnomalyColumn(key)
                    ? editActivity(day, val)
                    : editField(day, key, val)
              "
            />
          </div>
        </template>
      </a-table>
    </template>
    <PlanDetail
      v-else
      :key="slot.day"
      :panel="panel"
      :detail="slot"
      :day-label="dayLabel(slot.day)"
      :changes="changes"
      :invalid="invalid"
      :has-invalid="hasInvalid"
      :disabled="disabled"
      :working="working"
      @back="closeDetail"
      @reset="resetDay"
      @change="updateOverride"
      @inherit="inheritOverride"
      @invalid="markInvalid"
    />
  </a-form>
</template>
