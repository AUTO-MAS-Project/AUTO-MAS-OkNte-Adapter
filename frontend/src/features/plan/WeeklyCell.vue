<script setup lang="ts">
import { computed } from 'vue'
import type { translateEditorLabel } from '../../shared/editorLabels'
import { hasWeeklyOverride, weeklyEnabled, weeklyTargets, type PlanConfigs } from './planDays'

const props = defineProps<{
  configs: PlanConfigs
  options: string[]
  label: string
  t: (key: string, params?: Parameters<typeof translateEditorLabel>[2]) => string
  disabled?: boolean
}>()
const emit = defineEmits<{ save: [targets: string[] | null] }>()

const overridden = computed(() => hasWeeklyOverride(props.configs))
const targets = computed(() => weeklyTargets(props.configs))
const active = computed(() => weeklyEnabled(props.configs))
/** 未覆写时留空显示占位「继承」，已覆写时显式回显目标（空数组即显式关闭）。 */
const value = computed<string[] | undefined>(() =>
  overridden.value ? (active.value ? targets.value : []) : undefined
)
const choices = computed(() => props.options.map(option => ({ value: option, label: option })))

function change(next: unknown) {
  emit(
    'save',
    (Array.isArray(next) ? next : []).map(item => String(item))
  )
}

function inherit() {
  emit('save', null)
}
</script>

<template>
  <div class="oknte-weekly-cell">
    <a-select
      mode="multiple"
      size="small"
      class="oknte-weekly-select"
      :value="value"
      :options="choices"
      :placeholder="t('plan.inherit')"
      :aria-label="label"
      :disabled="disabled || !choices.length"
      :max-tag-count="1"
      @change="change"
    />
    <a-button
      v-if="overridden"
      type="link"
      size="small"
      class="oknte-weekly-inherit"
      :disabled="disabled"
      :title="t('plan.weeklyInherit')"
      @click="inherit"
    >
      {{ t('plan.weeklyInheritShort') }}
    </a-button>
  </div>
</template>

<style scoped>
.oknte-weekly-cell {
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 2px;
  min-width: 0;
}

.oknte-weekly-select {
  width: 100%;
}

.oknte-weekly-inherit {
  align-self: flex-end;
  padding: 0;
  height: auto;
  font-size: 12px;
}
</style>
