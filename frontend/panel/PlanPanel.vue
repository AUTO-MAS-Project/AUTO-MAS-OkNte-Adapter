<script setup lang="ts">
import { computed, onMounted, ref, shallowRef, watch } from 'vue'
import { usePanel } from './bridge'
import ConfigEditor, { type EditorDetail } from './ConfigEditor.vue'
import { useEditorDraft } from './editorDraft'

type Overview = { mode: string; rotateDays: number; slots: string[]; currentSlot: string }
type Slot = EditorDetail & { day: string; referenceScriptId: string | null }

const panel = usePanel()
const { config, t, disabled, error, status, working } = panel
const overview = shallowRef<Overview>()
const slot = shallowRef<Slot>()
const draft = useEditorDraft()
const { changes, invalid, hasInvalid } = draft
const initial = ref('')
const dirty = computed(() => initial.value !== JSON.stringify(changes.value) || hasInvalid.value)
const planMode = computed(() => JSON.stringify([config.value.Info?.Mode, config.value.Info?.RotateDays]))
const loadedMode = ref('')

function dayLabel(day: string) {
  const ordinal = /^Day(\d+)$/.exec(day)?.[1]
  return ordinal ? t('plan.rotationDay', { number: ordinal }) : t('plan.day.' + day)
}

const pathFor = (day: string) => '/slots/' + encodeURIComponent(day)

async function loadSlot(day: string) {
  const next = await panel.editor<Slot>('GET', pathFor(day))
  slot.value = next
  draft.reset(next)
  initial.value = JSON.stringify(changes.value)
}

async function loadOverview(refresh = false) {
  loadedMode.value = planMode.value
  const next = await panel.editor<Overview>('GET')
  overview.value = next
  if (!slot.value) {
    const raw = panel.requestedPlanDay.value?.trim()
    const requestedDay = raw && /^\d+$/.test(raw) ? `Day${Number(raw)}` : raw
    await loadSlot(requestedDay && next.slots.includes(requestedDay) ? requestedDay : next.currentSlot)
  } else {
    const selected = next.slots.includes(slot.value.day) ? slot.value.day : next.currentSlot
    if ((refresh || selected !== slot.value.day) &&
      (!dirty.value || await panel.confirm(t('plan.discardDraft')))) {
      await loadSlot(selected)
    }
  }
}

function selectDay(day: string) {
  return panel.run(async () => {
    if (day === slot.value?.day || (dirty.value && !await panel.confirm(t('plan.discardDraft')))) return
    await loadSlot(day)
  })
}

function save(reset = false) {
  return panel.run(async () => {
    const current = slot.value
    if (!current || (reset && !await panel.confirm(t('plan.confirmReset')))) return
    await panel.editor('PUT', pathFor(current.day), { configs: reset ? {} : changes.value })
    if (reset) draft.reset()
    initial.value = JSON.stringify(changes.value)
    status.value = t('common.saved')
    await loadSlot(current.day)
  })
}

watch([planMode, working], ([mode, busy]) => {
  if (!busy && loadedMode.value && mode !== loadedMode.value) void panel.run(loadOverview)
})

onMounted(() => void panel.run(async () => {
  await panel.initialize()
  await loadOverview()
}))
</script>

<template>
  <div class="stack">
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="status" role="status">{{ status }}</p>
    <section class="section stack">
      <h2>{{ t('plan.slots') }}</h2>
      <template v-if="overview">
        <p>{{ t('config.Info.Mode.options.' + overview.mode) }} ·
          {{ t('plan.currentSlot', { day: dayLabel(overview.currentSlot) }) }}</p>
        <nav class="panel-nav" :aria-label="t('plan.slots')">
          <button v-for="day in overview.slots" :key="day" type="button" :disabled="working"
            :aria-current="day === overview.currentSlot ? 'date' : undefined"
            :aria-pressed="day === slot?.day" @click="selectDay(day)">{{ dayLabel(day) }}</button>
        </nav>
      </template>
      <div class="actions">
        <button type="button" :disabled="working" @click="panel.run(() => loadOverview(true))">{{ t('common.reload') }}</button>
      </div>
    </section>
    <section v-if="slot" class="section stack">
      <h2>{{ dayLabel(slot.day) }}</h2>
      <p>{{ slot.referenceScriptId
        ? t('plan.reference', { script: slot.referenceScriptId })
        : t('plan.defaultReference') }}</p>
      <p class="field-hint">{{ t('plan.inheritHint') }}</p>
      <ConfigEditor :key="slot.day" :panel="panel" :detail="slot" :changes="changes" :invalid="invalid" plan
        @change="draft.change" @inherit="draft.inherit" @invalid="draft.markInvalid" />
      <div class="actions">
        <button type="button" :disabled="disabled || !dirty || hasInvalid" @click="save()">{{ t('plan.save') }}</button>
        <button type="button" :disabled="disabled || (!dirty && !Object.keys(changes).length)" @click="save(true)">
          {{ t('plan.reset') }}
        </button>
      </div>
      <p v-if="hasInvalid" role="alert">{{ t('fields.invalidJson') }}</p>
    </section>
  </div>
</template>
