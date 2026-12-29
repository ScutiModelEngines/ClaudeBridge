<script setup lang="ts">
import {computed, inject, nextTick, onMounted, ref, useId} from "vue"
import {press} from "../ui/usePress"
import {pinNote, pinsFor, pinsPersist, pinsUnsaved, retryPinSave, writePinNote} from "./pin-notes"
import {ThreadKey} from "./types"

const MAX_HEIGHT = 200
const props = defineProps<{messageId?: string}>()
const thread = inject(ThreadKey)!
const fieldId = useId()
const persistent = pinsPersist()
const field = ref<HTMLTextAreaElement>()

const pinned = computed(() => !!props.messageId && !!pinsFor(thread.sessionId)[props.messageId])
const note = computed(() => pinNote(thread.sessionId, props.messageId))
const unsaved = computed(() => pinsUnsaved(thread.sessionId))

function fit(element: HTMLTextAreaElement | undefined) {
  if (!element) return
  element.style.height = "auto"
  element.style.height = Math.min(element.scrollHeight, MAX_HEIGHT) + "px"
}

function typed(event: Event) {
  const element = event.target as HTMLTextAreaElement
  if (props.messageId) writePinNote(thread.sessionId, props.messageId, element.value)
  fit(element)
}

onMounted(() => nextTick(() => fit(field.value)))

async function retry(event: Event) {
  const button = event.currentTarget as HTMLButtonElement
  await press(button, () => {
    if (!retryPinSave(thread.sessionId)) throw new Error("Still not saved")
  }, {lazy: true, done: "Saved", fail: "Not saved"})
}
</script>

<template>
  <div v-if="pinned" class="pin-note">
    <label class="sr-only" :for="fieldId">Note for the pinned reply</label>
    <textarea ref="field" :id="fieldId" class="pin-note-field" :value="note" rows="1" placeholder="Add a note to this pin…"
      spellcheck="false" @input="typed"></textarea>
    <p v-if="!persistent" class="pin-note-memory small muted">Pins and notes stay in memory on this server and clear when you reload.</p>
    <p v-if="unsaved" class="pin-note-unsaved" role="alert">
      <span>Note not saved.</span>
      <button type="button" class="pin-note-retry" @click="retry">Retry</button>
    </p>
  </div>
</template>

<style scoped>
.pin-note { display: grid; gap: 4px; margin-block-start: 6px; }
.pin-note-field {
  width: 100%; min-height: 32px; max-height: 200px; padding: 6px 9px; resize: none; overflow-y: auto; scrollbar-gutter: stable;
  font-size: 13px; line-height: 1.45; color: var(--text); background: var(--surface);
  border: 1px solid var(--edge); border-radius: var(--radius);
}
.pin-note-field:focus { background: var(--hover); }
@media (max-width: 699px) { .pin-note-field { font-size: 16px; } }
.pin-note-unsaved { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--error); }
.pin-note-retry { padding: 1px 6px; font-size: 12px; color: var(--error); border: 1px solid color-mix(in srgb, var(--error) 55%, var(--edge)); border-radius: var(--radius); }
.pin-note-retry:is(:hover, [data-lit]):not(:disabled) { background: var(--error-soft); border-color: var(--error); }
</style>
