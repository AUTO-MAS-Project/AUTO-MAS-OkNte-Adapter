<script setup lang="ts">
import { computed, onMounted, ref, shallowRef, watch } from 'vue'
import { ReloadOutlined, SaveOutlined, UndoOutlined } from '@ant-design/icons-vue'
import { SectionCard } from '@auto-mas/ui'
import { usePanel, type HostPluginPanelContext } from './bridge'
import ConfigEditor, { type EditorDetail } from './ConfigEditor.vue'
import { useEditorDraft } from './editorDraft'

type Overview = { mode: string; rotateDays: number; slots: string[]; currentSlot: string }
type Slot = EditorDetail & { day: string; referenceScriptId: string | null }

const props = defineProps<{ panel: HostPluginPanelContext }>()
const panel = usePanel(props.panel)
const { config, t, disabled, error, working } = panel

const overview = shallowRef<Overview>()
const slot = shallowRef<Slot>()
const draft = useEditorDraft()
const { changes, invalid, hasInvalid } = draft
const initial = ref('')
const dirty = computed(() => initial.value !== JSON.stringify(changes.value) || hasInvalid.value)
const planMode = computed(() =>
  JSON.stringify([config.value.Info?.Mode, config.value.Info?.RotateDays])
)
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
    await loadSlot(
      requestedDay && next.slots.includes(requestedDay) ? requestedDay : next.currentSlot
    )
  } else {
    const selected = next.slots.includes(slot.value.day) ? slot.value.day : next.currentSlot
    if (
      (refresh || selected !== slot.value.day) &&
      (!dirty.value || (await panel.confirm(t('plan.discardDraft'))))
    ) {
      await loadSlot(selected)
    }
  }
}

function selectDay(day: string) {
  return panel.run(async () => {
    if (
      day === slot.value?.day ||
      (dirty.value && !(await panel.confirm(t('plan.discardDraft'))))
    )
      return
    await loadSlot(day)
  })
}

function save(reset = false) {
  return panel.run(async () => {
    const current = slot.value
    if (!current || (reset && !(await panel.confirm(t('plan.confirmReset'))))) return
    await panel.editor('PUT', pathFor(current.day), { configs: reset ? {} : changes.value })
    if (reset) draft.reset()
    initial.value = JSON.stringify(changes.value)
    panel.notify(t('common.saved'))
    await loadSlot(current.day)
  })
}

watch([planMode, working], ([mode, busy]) => {
  if (!busy && loadedMode.value && mode !== loadedMode.value) void panel.run(loadOverview)
})

onMounted(() => void panel.run(() => loadOverview()))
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

    <SectionCard variant="plain" :title="t('plan.slots')">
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
            @click="panel.run(() => loadOverview(true))"
          >
            <template #icon><ReloadOutlined /></template>
            {{ t('common.reload') }}
          </a-button>
        </a-space>
      </template>

      <a-spin v-if="!overview && working" />
      <a-space v-else-if="overview" wrap :aria-label="t('plan.slots')">
        <a-button
          v-for="day in overview.slots"
          :key="day"
          :type="day === slot?.day ? 'primary' : 'default'"
          :class="{ 'oknte-slot-current': day === overview.currentSlot && day !== slot?.day }"
          :disabled="working"
          :aria-current="day === overview.currentSlot ? 'date' : undefined"
          :aria-pressed="day === slot?.day"
          @click="selectDay(day)"
        >
          {{ dayLabel(day) }}
        </a-button>
      </a-space>
    </SectionCard>

    <SectionCard
      v-if="slot"
      variant="plain"
      :title="dayLabel(slot.day)"
      :subtitle="
        slot.referenceScriptId
          ? t('plan.reference', { script: slot.referenceScriptId })
          : t('plan.defaultReference')
      "
    >
      <template #actions>
        <a-space wrap>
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
