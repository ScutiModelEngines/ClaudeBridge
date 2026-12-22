<script setup lang="ts">
import {computed, nextTick, onUnmounted, ref, watch} from "vue"
import Icon from "../ui/Icon.vue"
import {pressOnly} from "../ui/usePress"
import {actionPending, runAction} from "./actions"
import {useActiveSession} from "./useActiveSession"

// cleared: the card closed while it had the focus, so the parent gives it back to the message box.
const emit = defineEmits<{cleared: []}>()
const {store, activeId, session} = useActiveSession()
const card = ref<HTMLElement>()
const allow = ref<HTMLButtonElement>()
const request = computed(() => session.value?.pendingPermission ?? null)
const queue = computed(() => session.value?.permissionQueue ?? [])
const page = computed(() => session.value?.permissionPage ?? 0)
const acting = computed(() => actionPending(activeId.value, "permission"))
const suggestions = computed(() => Boolean(request.value?.suggestions?.length))
const command = computed(() => {
  const input = request.value?.input
  if (typeof input === "string") return input
  const fields = (input ?? {}) as {command?: string; file_path?: string}
  return fields.command ?? fields.file_path ?? (input == null ? "" : JSON.stringify(input, null, 2))
})

async function focusAllow() {
  await nextTick()
  allow.value?.focus()
}
// Runs before the DOM update, while the old card still holds the focus.
watch(request, (next, before) => {
  if (next) return void focusAllow()
  if (!before) return
  const focus = document.activeElement
  if (card.value?.contains(focus) || focus === document.body) emit("cleared")
}, {immediate: true})

async function answer(event: MouseEvent, action: "allow" | "always" | "deny") {
  pressOnly(event.currentTarget as HTMLElement)
  const asked = request.value
  const id = activeId.value
  if (!asked?.request_id) return
  const success = await runAction(store, "permission", () => store.actions.answerPermission(asked.request_id!,
    action === "deny" ? "deny" : "allow", action === "always"))
  if (!success && activeId.value === id && request.value?.request_id === asked.request_id) void focusAllow()
}

// The answer shows as a small chip for a few seconds, then goes.
const result = computed(() => session.value?.permissionResult ?? null)
const resultGone = ref(false)
let resultTimer: ReturnType<typeof setTimeout> | undefined
watch(() => result.value?.request_id, () => {
  resultGone.value = false
  clearTimeout(resultTimer)
  if (result.value) resultTimer = setTimeout(() => { resultGone.value = true }, 4000)
}, {immediate: true})
onUnmounted(() => clearTimeout(resultTimer))

defineExpose({focusAllow})
</script>

<template>
  <section id="permission" ref="card" class="permission-card" aria-labelledby="permission-heading" :hidden="!request">
    <div class="row spread permission-head">
      <h2 id="permission-heading" tabindex="-1">{{ request?.name }} needs permission</h2>
      <div id="permission-pager" class="row permission-pager" :hidden="queue.length < 2">
        <button id="permission-prev" type="button" class="icon-button" aria-label="Previous request" title="Previous request"
          :disabled="page === 0 || acting" @click="store.actions.setPermissionPage(page - 1)"><Icon name="chevron" /></button>
        <span id="permission-page" class="small muted number" role="status">{{ page + 1 }} of {{ queue.length }}</span>
        <button id="permission-next" type="button" class="icon-button" aria-label="Next request" title="Next request"
          :disabled="page === queue.length - 1 || acting" @click="store.actions.setPermissionPage(page + 1)"><Icon name="chevron" /></button>
      </div>
    </div>
    <p id="permission-description" class="small muted">{{ request?.description }}</p>
    <pre tabindex="0" aria-label="Command awaiting permission">{{ command }}</pre>
    <div class="row wrap">
      <button id="allow" ref="allow" type="button" class="primary" data-permission="allow" :disabled="acting"
        @click="answer($event, 'allow')">Allow</button>
      <button type="button" class="secondary" data-permission="always" aria-describedby="permission-suggestion"
        :hidden="!suggestions" :disabled="acting" @click="answer($event, 'always')">Allow always</button>
      <button type="button" class="secondary" data-permission="deny" :disabled="acting" @click="answer($event, 'deny')">Deny</button>
      <span id="permission-suggestion" class="small muted" :hidden="!suggestions">Suggested for this command</span>
    </div>
  </section>
  <p id="permission-result" class="result-note permission-result" role="status" :hidden="!result || resultGone">
    <template v-if="result">
      <Icon :name="result.behavior === 'allow' ? 'check' : 'close'" :extra="result.behavior === 'allow' ? 'positive' : 'error'" />
      {{ result.behavior === "allow" ? "Allowed" : "Denied" }} {{ result.name }}
    </template>
  </p>
</template>
