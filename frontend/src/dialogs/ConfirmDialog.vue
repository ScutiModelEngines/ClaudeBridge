<script setup lang="ts">
import {computed, nextTick, ref, watch} from "vue"
import {resolveConfirm, useDialogs, type ConfirmOptions} from "../ui/dialogs"
import AppDialog from "../ui/AppDialog.vue"
import {toastError} from "../ui/toasts"

const dialogs = useDialogs()
const open = computed(() => dialogs.state.confirm?.open === true)
const options = computed(() => dialogs.state.confirm?.payload as ConfirmOptions | undefined)
const danger = computed(() => options.value?.danger !== false)

const busy = ref(false)
const yesButton = ref<HTMLButtonElement>()

watch(open, (value) => {
  if (value) busy.value = false
}, {immediate: true})

function onOpenChange(value: boolean) {
  if (!value) resolveConfirm(false)
}
function cancel() {
  resolveConfirm(false)
}

async function submit() {
  if (busy.value || !options.value) return
  const current = options.value
  busy.value = true
  try {
    await current.run()
    resolveConfirm(true)
  } catch (failure) {
    toastError(failure)
  } finally {
    busy.value = false
  }
  await nextTick()
  if (open.value && document.activeElement === document.body) yesButton.value?.focus()
}
</script>

<template>
  <AppDialog id="confirm-action" labelledby="confirm-heading" aria-describedby="confirm-copy" :open="open" @update:open="onOpenChange">
    <h2 id="confirm-heading">{{ options?.title ?? "" }}</h2>
    <p id="confirm-copy">{{ options?.text ?? "" }}</p>
    <form @submit.prevent="submit">
      <div class="dialog-actions">
        <button type="button" data-close="confirm-action" :disabled="busy" @click="cancel">Cancel</button>
        <button ref="yesButton" type="submit" class="secondary" :class="{error: danger}" id="confirm-yes" :disabled="busy" autofocus>{{ options?.label ?? "" }}</button>
      </div>
    </form>
  </AppDialog>
</template>
