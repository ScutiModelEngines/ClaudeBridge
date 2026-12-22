<script setup lang="ts">
import {ref} from "vue"
import {askConfirm, type ConfirmOptions} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import {HOLD_MS, press, pressOnly} from "../ui/usePress"

// `work` answers the result text, or throws. `busy` is for work the panel started by itself.
// `leaves`: the press hides the button, so it only plays the press animation.
const props = defineProps<{
  label: string; icon: string; title?: string; busy?: boolean; submit?: boolean; hidden?: boolean
  leaves?: boolean; confirm?: Omit<ConfirmOptions, "run">; work: () => unknown
}>()
const emit = defineEmits<{done: []}>()
const button = ref<HTMLButtonElement>()
const pressing = ref(false) // keeps a button that its own success hides until the result was seen

async function run() {
  if (!button.value || props.busy || pressing.value) return
  if (props.leaves) {
    pressOnly(button.value)
    setTimeout(props.work, 180)
    return
  }
  pressing.value = true
  const result = await press(button.value, props.work, {lazy: true, tip: (text) => String(text ?? "Done")})
  setTimeout(() => { pressing.value = false }, HOLD_MS)
  if (result?.ok) emit("done")
}

function onClick() {
  if (props.submit) return // the form checks its fields, then calls run
  if (props.confirm) void askConfirm({...props.confirm, run: () => { void run() }})
  else void run()
}
defineExpose({run})
</script>

<template>
  <button ref="button" :type="submit ? 'submit' : 'button'" class="icon-button connections-button" :title="title ?? label"
    :aria-label="label" :hidden="hidden && !pressing" :disabled="busy" :aria-busy="busy ? 'true' : 'false'" @click="onClick">
    <Icon :name="icon" />
    <span class="spinner" :hidden="!busy || pressing" />
  </button>
</template>
