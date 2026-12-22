<script setup lang="ts">
import {computed, inject, nextTick, ref, watch} from "vue"
import type {Store} from "../store/types"
import {FakeKey, StoreKey} from "../store/types"
import {useDialogs} from "../ui/dialogs"
import AppDialog from "../ui/AppDialog.vue"

const store = inject(StoreKey) as Store
const fake = inject(FakeKey, false)
const dialogs = useDialogs()
const open = computed(() => dialogs.state["end-session"]?.open === true)

const error = ref("")
const busy = ref(false)
const endButton = ref<HTMLButtonElement>()
let sessionId: string | null = null

watch(open, (value) => {
  if (value) {
    sessionId = store.state.activeId
    error.value = ""
    busy.value = false
  }
}, {immediate: true})

function onOpenChange(value: boolean) {
  if (!value) dialogs.close("end-session")
}

// Old closeSession dropped the saved draft of the closed session; the in-memory draft belongs to the composer.
function clearDraft(id: string) {
  const prefix = fake ? "bridge-demo-draft:" : "bridge-draft:"
  try { sessionStorage.removeItem(prefix + id) } catch { /* storage unavailable */ }
}

async function submit() {
  if (busy.value || sessionId === null || store.state.activeId !== sessionId) return
  const id = sessionId
  error.value = ""
  busy.value = true
  let success = false
  try {
    await store.actions.closeSession(id)
    clearDraft(id)
    success = true
  } catch (failure) {
    error.value = failure instanceof Error ? failure.message : String(failure)
  }
  busy.value = false
  if (success) dialogs.close("end-session")
  else {
    await nextTick()
    endButton.value?.focus()
  }
}
</script>

<template>
  <AppDialog id="end-session" labelledby="end-heading" aria-describedby="end-copy" :open="open" @update:open="onOpenChange">
    <h2 id="end-heading">Close session?</h2>
    <p id="end-copy">The Claude conversation file stays on disk.</p>
    <form @submit.prevent="submit">
      <p class="small error result-note" id="end-error" role="alert" :hidden="!error">{{ error }}</p>
      <div class="dialog-actions">
        <button type="button" data-close="end-session" :disabled="busy" @click="dialogs.close('end-session')">Cancel</button>
        <button ref="endButton" type="submit" class="secondary error" :disabled="busy" autofocus>Close session</button>
      </div>
    </form>
  </AppDialog>
</template>
