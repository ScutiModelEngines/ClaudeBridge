<script setup lang="ts">
import {computed, ref} from "vue"

const props = defineProps<{
  percent: number | null
  description: string
  label: string
  suffix?: string
  button?: boolean
  focused?: boolean
  shift?: number
}>()
const root = ref<HTMLElement>()
const details = ref<HTMLElement>()
const value = computed(() => props.percent == null ? "—" : `${props.percent}%`)
const letters = computed(() => Array.from(`${props.label} ${value.value}${props.suffix ?? ""}`))
const severity = computed(() => props.percent == null ? "" : props.percent >= 90 ? "crit" : props.percent >= 70 ? "warn" : "")
const offset = computed(() => String(100 - Math.max(0, Math.min(100, props.percent ?? 0))))

defineExpose({root, details})
</script>

<template>
  <component :is="button ? 'button' : 'span'" ref="root" class="chat-metric" :class="severity" :type="button ? 'button' : undefined"
    :role="button ? undefined : 'img'" :aria-label="description" :data-focus="focused ? '' : undefined"
    :style="focused ? {'--shift': (shift ?? 0) + 'px'} : undefined">
    <svg class="metric-ring" viewBox="0 0 24 24" aria-hidden="true"><circle class="ring-track" cx="12" cy="12" r="9" /><circle class="ring-value" cx="12" cy="12" r="9" pathLength="100" :style="{strokeDashoffset: offset}" /></svg>
    <span class="metric-value">{{ value }}</span>
    <span ref="details" class="metric-details" aria-hidden="true"><span v-for="(letter, index) in letters" :key="index + letter" :style="{'--enter-delay': index * 12 + 'ms', '--exit-delay': (letters.length - 1 - index) * 12 + 'ms'}">{{ letter }}</span></span>
  </component>
</template>
