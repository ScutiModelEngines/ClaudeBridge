<script setup lang="ts">
import {computed, onUnmounted, watch} from "vue"
import {dateOf} from "../lib/format"
import type {Notice} from "../store/types"
import Icon from "../ui/Icon.vue"
import {pressOnly} from "../ui/usePress"
import {useActiveSession} from "./useActiveSession"

// error: a failure that belongs to no session, such as at start.
const props = defineProps<{error?: string}>()
const emit = defineEmits<{
  "dismiss-error": []
  // The banner took the focus with it; waiting says a permission request is open.
  dismissed: [state: {waiting: boolean}]
}>()
const {store, activeId, session, waiting} = useActiveSession()
const notice = computed<Notice | null>(() => session.value?.notice
  ?? (props.error ? {type: "error", text: props.error} : null))
const copy = computed(() => {
  const at = notice.value?.resets_at
  const reset = at == null ? null : dateOf(at)
  return reset && !Number.isNaN(+reset)
    ? "Resets " + reset.toLocaleString(undefined, {weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit"})
    : ""
})

let timer: ReturnType<typeof setTimeout> | undefined
watch(() => session.value?.notice, (next) => {
  clearTimeout(timer)
  if (next?.text !== "Resumed session.") return
  const id = activeId.value
  timer = setTimeout(() => {
    if (id !== null && store.state.byId[id]?.notice === next) store.dispatch({type: "ui:dismiss", session_id: id})
  }, 4000)
}, {immediate: true})
onUnmounted(() => clearTimeout(timer))

function dismiss(event: MouseEvent) {
  pressOnly(event.currentTarget as HTMLElement)
  if (session.value?.notice && activeId.value !== null) store.dispatch({type: "ui:dismiss", session_id: activeId.value})
  else emit("dismiss-error")
  emit("dismissed", {waiting: waiting.value})
}
</script>

<template>
  <section id="banner" class="banner row spread" :hidden="!notice" :data-kind="notice?.type === 'error' ? 'provider' : 'usage'"
    aria-label="Session notice" aria-live="polite">
    <div class="row"><Icon name="info" /><div class="row wrap banner-copy"><strong id="banner-title">{{ notice?.text }}</strong><span id="banner-copy" class="small muted">{{ copy }}</span></div></div>
    <button id="dismiss-banner" type="button" class="icon-button" aria-label="Dismiss banner" title="Dismiss banner" @click="dismiss"><Icon name="close" /></button>
  </section>
</template>
