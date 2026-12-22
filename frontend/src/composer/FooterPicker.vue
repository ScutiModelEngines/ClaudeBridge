<script setup lang="ts">
import {ref, watch} from "vue"
import type {Choice} from "../lib/choices"
import Icon from "../ui/Icon.vue"
import MenuPopover from "../ui/MenuPopover.vue"

const props = defineProps<{
  name: "provider" | "model" | "effort" | "mode"
  choices: Choice[]
  value: string
  label: string
  // Set for pickers whose button shows only a mark; the label then is the tooltip and screen-reader text.
  buttonMark?: string
  disabled: boolean
}>()
const emit = defineEmits<{pick: [value: string]; opened: []}>()
const button = ref<HTMLButtonElement>()
const menu = ref<InstanceType<typeof MenuPopover>>()

// The effort level is a number ("–" when none is set), not an icon.
const isText = (mark: string) => /^[\d–]$/.test(mark)
const iconName = (mark: string) => document.getElementById("i-" + mark) ? mark : "plug"
watch(() => props.disabled, (disabled) => { if (disabled) menu.value?.close() })

function onKey(event: KeyboardEvent) {
  if (event.key !== "ArrowDown") return
  event.preventDefault()
  menu.value?.open(button.value)
  menu.value?.focusFirst()
}
function pick(value: string) {
  menu.value?.close()
  button.value?.focus()
  if (value !== props.value) emit("pick", value)
}
// Gives the focus back after the choice was saved and the button was disabled meanwhile.
defineExpose({refocus: () => { if (document.activeElement === document.body && !props.disabled) button.value?.focus() }})
</script>

<template>
  <button :id="name + '-button'" ref="button" type="button" :popovertarget="name + '-menu'" :title="label" :disabled="disabled" @keydown="onKey">
    <span><template v-if="buttonMark"><span v-if="isText(buttonMark)">{{ buttonMark }}</span><Icon v-else :name="iconName(buttonMark)" /><span class="sr-only">{{ label }}</span></template><template v-else>{{ label }}</template></span>
    <Icon name="down" />
  </button>
  <Teleport to="body">
    <MenuPopover :id="name + '-menu'" ref="menu" :anchor="button" :aria-label="name[0].toUpperCase() + name.slice(1) + ' options'"
      @toggle="$event && emit('opened')">
      <template v-for="(choice, index) in choices" :key="choice.value">
        <hr v-if="index > 0 && choice.group !== choices[index - 1].group">
        <button type="button" :aria-pressed="choice.value === value" :disabled="choice.disabled" @click="pick(choice.value)">
          <Icon v-if="choice.mark" :name="iconName(choice.mark)" />{{ choice.label }}
        </button>
      </template>
    </MenuPopover>
  </Teleport>
</template>
