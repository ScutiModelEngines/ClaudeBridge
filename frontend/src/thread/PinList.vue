<script setup lang="ts">
import {computed, inject, ref, watch} from "vue"
import {askConfirm} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import {press, pressOnly} from "../ui/usePress"
import {textOf} from "./message-text"
import {needsUnpinConfirm, pinsFor, pinsPersist, pinsUnsaved, retryPinSave, unavailablePinIds, unpin} from "./pin-notes"
import {ThreadKey} from "./types"

const emit = defineEmits<{jump: [messageId: string]}>()
const thread = inject(ThreadKey)!

interface Entry { id: string; note: string; available: boolean; snippet: string; order: number }

const open = ref(false)
const toggleButton = ref<HTMLButtonElement>()
const sessionId = computed(() => thread.sessionId)
const persistent = pinsPersist()

const entries = computed<Entry[]>(() => {
  const pins = pinsFor(sessionId.value)
  if (!Object.keys(pins).length) return []
  const messages = thread.session?.messages ?? []
  const byId = new Map<string, {order: number; snippet: string}>()
  messages.forEach((message, order) => {
    const id = message.message_id
    if (!id || !pins[id] || message.role !== "assistant" || byId.has(id)) return
    const text = textOf(message).replace(/\s+/g, " ").trim()
    byId.set(id, {order, snippet: text.length > 96 ? text.slice(0, 95).trimEnd() + "…" : text})
  })
  const gone = new Set(unavailablePinIds(pins, new Set(byId.keys())))
  return Object.entries(pins)
    .map(([id, pin]): Entry => {
      const known = byId.get(id)
      return {id, note: pin.note ?? "", available: !gone.has(id), snippet: known?.snippet ?? "", order: known?.order ?? Number.MAX_SAFE_INTEGER}
    })
    .sort((a, b) => (a.available === b.available ? a.order - b.order : a.available ? -1 : 1))
})

const unsaved = computed(() => pinsUnsaved(sessionId.value))
watch(sessionId, () => { open.value = false })
watch(() => entries.value.length, (count) => { if (!count) open.value = false })

function jump(entry: Entry) {
  if (entry.available) emit("jump", entry.id)
}

async function remove(entry: Entry, event: Event) {
  pressOnly(event.currentTarget as HTMLButtonElement)
  if (needsUnpinConfirm(pinsFor(sessionId.value), entry.id)) {
    const ok = await askConfirm({title: "Unpin this reply?", text: "Its note will be removed with the pin.", label: "Unpin", run: () => {}})
    if (!ok) return
  }
  unpin(sessionId.value, entry.id)
}

async function retry(event: Event) {
  await press(event.currentTarget as HTMLButtonElement, () => {
    if (!retryPinSave(sessionId.value)) throw new Error("Still not saved")
  }, {lazy: true, done: "Saved", fail: "Not saved"})
}

function onKeydown(event: KeyboardEvent) {
  if (event.key !== "Escape" || !open.value) return
  event.stopPropagation()
  open.value = false
  toggleButton.value?.focus()
}

function noteLine(entry: Entry): string {
  return entry.available ? entry.snippet || "Reply without text" : "Pinned reply unavailable"
}

defineExpose({toggle: () => { if (entries.value.length) open.value = !open.value }})
</script>

<template>
  <div v-if="entries.length || unsaved" class="pin-list" @keydown="onKeydown">
    <div v-if="entries.length" class="pin-panel" :hidden="!open" id="pin-panel" role="region" aria-label="Pinned replies">
      <div class="pin-panel-head">
        <span class="pin-panel-title">Pinned replies ({{ entries.length }})</span>
        <button type="button" class="icon-button" aria-label="Close pinned replies" title="Close" @click="open = false; toggleButton?.focus()">
          <Icon name="close" />
        </button>
      </div>
      <ul class="pin-entries">
        <li v-for="entry in entries" :key="entry.id" class="pin-entry" :data-available="entry.available ? '' : undefined">
          <button type="button" class="pin-entry-jump" :disabled="!entry.available"
            :aria-label="entry.available ? 'Jump to pinned reply: ' + noteLine(entry) : 'Pinned reply unavailable: removed from the chat'"
            :title="entry.available ? 'Jump to this reply' : 'Removed by a rewind'" @click="jump(entry)">
            <Icon name="pin" />
            <span class="pin-entry-text">
              <span class="pin-entry-snippet">{{ noteLine(entry) }}</span>
              <span v-if="entry.note" class="pin-entry-note">{{ entry.note }}</span>
              <span v-if="!entry.available" class="pin-entry-gone">Removed by a rewind</span>
            </span>
          </button>
          <button type="button" class="icon-button pin-entry-remove" :aria-label="'Unpin reply: ' + noteLine(entry)" title="Unpin" @click="remove(entry, $event)">
            <Icon name="trash" />
          </button>
        </li>
      </ul>
      <p class="pin-panel-foot small muted">{{ persistent
        ? "Pins and notes stay in this browser on this device."
        : "Pins and notes stay in memory on this server and clear when you reload." }}</p>
    </div>
    <div class="pin-bar row">
      <button v-if="entries.length" ref="toggleButton" type="button" class="icon-button pin-toggle" :aria-expanded="open" aria-controls="pin-panel"
        :title="open ? 'Hide pinned replies' : 'Show pinned replies'" :aria-label="`Pinned replies (${entries.length})`" @click="open = !open">
        <Icon name="pin" /><span class="pin-count number">{{ entries.length }}</span>
      </button>
      <span v-if="unsaved" class="pin-unsaved row" role="alert">
        <span>Not saved</span>
        <button type="button" class="pin-retry" @click="retry">Retry</button>
      </span>
    </div>
  </div>
</template>

<style scoped>
.pin-list {
  position: relative; z-index: 4; grid-area: 2 / 1; align-self: end; justify-self: start;
  margin: 0 0 8px calc(var(--side) + var(--sb)); display: grid; gap: 6px; justify-items: start; max-width: min(420px, calc(100% - 2 * var(--side)));
}
.pin-bar { gap: 6px; }
.icon-button.pin-toggle {
  width: auto; min-width: 40px; padding: 0 8px; gap: 4px; display: inline-flex; align-items: center; color: var(--accent);
  background: var(--panel); border: 1px solid var(--line); border-radius: 999px; box-shadow: 0 4px 14px #0005;
}
.icon-button.pin-toggle:is(:hover, [data-lit]):not(:disabled) { background: var(--hover); }
.icon-button.pin-toggle[aria-expanded=true] { background: var(--accent-soft); }
.icon-button.pin-toggle .icon { width: 15px; height: 15px; }
.pin-count { font-size: 12px; color: var(--text); }
.pin-unsaved { gap: 6px; padding: 2px 8px; font-size: 12px; color: var(--error); background: var(--panel); border: 1px solid color-mix(in srgb, var(--error) 55%, var(--edge)); border-radius: var(--radius); }
.pin-retry { padding: 1px 6px; font-size: 12px; color: var(--error); border: 1px solid color-mix(in srgb, var(--error) 55%, var(--edge)); border-radius: var(--radius); }
.pin-retry:is(:hover, [data-lit]):not(:disabled) { background: var(--error-soft); border-color: var(--error); }
.pin-panel {
  position: absolute; bottom: calc(100% + 8px); left: 0; width: min(380px, 84vw); max-height: min(55vh, 440px);
  display: flex; flex-direction: column; overflow: hidden;
  background: var(--panel); border: 1px solid var(--line); border-radius: var(--radius); box-shadow: 0 8px 24px #0008;
}
.pin-panel-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 8px 8px 4px 12px; }
.pin-panel-title { font-size: 12px; font-weight: 600; color: var(--muted); }
.pin-entries { list-style: none; margin: 0; padding: 0 4px 4px; overflow: auto; scrollbar-gutter: stable; display: grid; gap: 2px; }
.pin-entry { display: flex; align-items: flex-start; gap: 2px; min-width: 0; }
.pin-entry-jump { flex: 1; min-width: 0; display: flex; align-items: flex-start; gap: 8px; padding: 8px; text-align: left; }
.pin-entry-jump .icon { width: 14px; height: 14px; margin-block-start: 2px; color: var(--accent); }
.pin-entry[data-available] .pin-entry-jump:is(:hover, [data-lit]):not(:disabled) { background: var(--hover); }
.pin-entry-text { min-width: 0; display: grid; gap: 4px; }
.pin-entry-snippet { font-size: 13px; color: var(--text); overflow-wrap: anywhere; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
.pin-entry-note { font-size: 12px; color: var(--muted); white-space: pre-wrap; overflow-wrap: anywhere; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.pin-entry-gone { font-size: 12px; color: var(--warn); }
.pin-entry:not([data-available]) .pin-entry-snippet { color: var(--muted); text-decoration: line-through; }
.pin-entry-remove { margin-block-start: 4px; }
.pin-panel-foot { padding: 8px 12px; border-block-start: 1px solid var(--line); }
@media (max-width: 699px) {
  .pin-panel { width: min(92vw, 380px); max-height: min(60vh, 520px); }
  .icon-button.pin-toggle { min-height: 40px; padding-inline: 10px; }
  .pin-entry-jump, .pin-entry-remove, .pin-retry { min-height: 44px; }
  .pin-entry-remove { width: 44px; height: 44px; }
}
</style>

<style>
.thread-hit { animation: thread-hit 1.4s ease-out; }
@keyframes thread-hit {
  0%, 45% { outline: 2px solid var(--accent); outline-offset: 2px; }
  100% { outline: 2px solid transparent; outline-offset: 2px; }
}
</style>
