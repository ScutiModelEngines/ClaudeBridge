<script setup lang="ts">
import {ref, computed, useId} from "vue"
import Icon from "./Icon.vue"
import MenuPopover from "./MenuPopover.vue"

interface Option {
  label: string
  value: string
  disabled?: boolean
  group?: string | number
  // One digit is a number badge; any other name is an icon, or the plug when the page lacks it.
  mark?: string
}

// Never put it inside a <label>: hover or press on anything in the label would light up the trigger. Pass `label` instead.
// Parent attributes (autofocus, aria-describedby) go to the trigger button, not the wrapper.
defineOptions({inheritAttrs: false})
const props = defineProps<{
  options: Option[]
  value: string
  label?: string
  disabled?: boolean
  autofocus?: boolean
  "aria-describedby"?: string
}>()
const emit = defineEmits<{"update:value": [value: string]}>()
const trigger = ref<HTMLButtonElement>()
const menu = ref<InstanceType<typeof MenuPopover>>()
const expanded = ref(false)
const menuId = useId()
const chosen = computed(() => props.options.find((o) => o.value === props.value))

function isNumber(mark: string): boolean {
  return /^\d$/.test(mark)
}
function iconName(mark: string): string {
  return document.getElementById(`i-${mark}`) ? mark : "plug"
}

function onTriggerKey(event: KeyboardEvent) {
  if (event.key !== "ArrowDown") return
  event.preventDefault()
  menu.value?.open(trigger.value)
  menu.value?.focusFirst()
}

function select(value: string) {
  menu.value?.close()
  trigger.value?.focus()
  if (value !== props.value) emit("update:value", value)
}
</script>

<template>
  <div class="select-menu">
    <button ref="trigger" class="dropdown-button" type="button" :disabled="disabled"
      :autofocus="props.autofocus" :aria-describedby="props['aria-describedby']"
      :aria-label="label ? `${label}: ${chosen?.label ?? ''}` : undefined" :aria-expanded="expanded"
      :popovertarget="menuId" @keydown="onTriggerKey">
      <span v-if="chosen?.mark && isNumber(chosen.mark)" class="mark">{{ chosen.mark }}</span>
      <Icon v-else-if="chosen?.mark" :name="iconName(chosen.mark)" />
      <span>{{ chosen?.label || label }}</span> <Icon name="down" />
    </button>
    <MenuPopover :id="menuId" ref="menu" :anchor="trigger" fit :aria-label="label && `${label} options`" @toggle="expanded = $event">
      <template v-for="(o, index) in options" :key="o.value">
        <hr v-if="index > 0 && o.group !== options[index - 1].group" />
        <button type="button" :disabled="o.disabled" :aria-pressed="o.value === value" @click="select(o.value)">
          <span v-if="o.mark && isNumber(o.mark)" class="mark">{{ o.mark }}</span>
          <Icon v-else-if="o.mark" :name="iconName(o.mark)" />
          {{ o.label }}
        </button>
      </template>
    </MenuPopover>
  </div>
</template>

<style>
/* No box of its own: the button is laid out by its parent, as a bare .dropdown-button is. */
.select-menu { display: contents; }
/* style.css does this for a bare .dropdown-button; here the trigger sits inside a wrapper. */
.row > :has(> .select-menu) ~ .icon-button:not(.primary):is(:hover, [data-lit]):not(:disabled) { border-left: 1px solid transparent; border-right: 2px solid var(--accent); }
</style>
