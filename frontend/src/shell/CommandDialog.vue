<script setup lang="ts">
import {computed, inject, nextTick, onMounted, onUnmounted, ref, watch} from "vue"
import {FakeKey, StoreKey} from "../store/types"
import {askConfirm, useDialogs} from "../ui/dialogs"
import AppDialog from "../ui/AppDialog.vue"
import CopyButton from "../ui/CopyButton.vue"
import Icon from "../ui/Icon.vue"
import {openNewChat} from "./new-chats"
import {API_BASE} from "../api/http"
import {canSend} from "../store/store-events"
import {download, markdown, matches, report} from "./commands"

const store = inject(StoreKey)!
const fake = inject(FakeKey, false)
const dialogs = useDialogs()
const open = ref(false)
const query = ref("")
const selected = ref(0)
const preview = ref("")
const active = computed(() => store.state.byId[store.state.activeId ?? ""])
const ready = computed(() => active.value && !active.value.loading &&
  (fake || active.value.connection === "open") && canSend(active.value.status) && active.value.messages.length > 0)
let pending: (() => void) | undefined

function exportChat() {
  if (!ready.value) return
  const text = markdown(active.value.messages)
  void askConfirm({title: "Export Markdown", text: "Visible messages may contain secrets. Save this chat to your device?",
    label: "Download", danger: false, run: () => download("conversation.md", text, "text/markdown")})
}

async function diagnostics() {
  preview.value = "Checking bridge…"
  let status, version
  if (!fake) {
    try {
      const url = new URL("../../health", new URL(API_BASE, location.href))
      const response = await fetch(url, {cache: "no-store", signal: AbortSignal.timeout(4000)})
      status = response.status
      if (response.ok) version = response.headers.get("X-Bridge-Version")
    } catch { /* unavailable */ }
  }
  if (open.value && preview.value) preview.value = report(store.state.providers, navigator.userAgent, status, version)
}

const rows = computed(() => [
  {label: "New chat", alias: "create session", run: () => openNewChat(store, () => dialogs.open("new-session"))},
  {label: "Settings", alias: "preferences", run: () => dialogs.open("settings")},
  {label: "Insert prompt", alias: "library templates", disabled: !active.value, run: () => window.dispatchEvent(new Event("bridge:prompts"))},
  {label: "Export Markdown", alias: "save download", disabled: !ready.value, run: exportChat},
  {label: "Diagnostics", alias: "report health", run: diagnostics},
  ...store.state.sessions.map(s => ({label: "Switch to " + (s.title || "Untitled chat"), alias: "chat session",
    disabled: s.id === store.state.activeId, run: () => store.actions.select(s.id)}))
].filter(row => matches(query.value, row.label, row.alias)))
watch(rows, () => { selected.value = Math.max(0, rows.value.findIndex(row => !row.disabled)) }, {immediate: true})

function show() {
  query.value = preview.value = ""
  selected.value = Math.max(0, rows.value.findIndex(row => !row.disabled))
  open.value = true
}
function choose(index: number) {
  const row = rows.value[index]
  if (!open.value || !row || row.disabled) return
  if (row.run === diagnostics) return void diagnostics()
  pending = row.run
  open.value = false
}
function closed() {
  const run = pending
  pending = undefined
  run?.()
}
function key(event: KeyboardEvent) {
  if (event.isComposing || event.defaultPrevented || event.altKey || event.shiftKey) return
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k" &&
    !document.querySelector("dialog[open]")) {
    event.preventDefault()
    show()
  }
}
function navigate(event: KeyboardEvent) {
  if (event.isComposing) return
  if (event.key === "Enter") {
    event.preventDefault()
    return choose(selected.value)
  }
  if (!["ArrowDown", "ArrowUp"].includes(event.key)) return
  event.preventDefault()
  const n = rows.value.length
  for (let i = 0; i < n; i++) {
    selected.value = (selected.value + (event.key === "ArrowDown" ? 1 : -1) + n) % n
    if (!rows.value[selected.value].disabled) break
  }
  void nextTick(() => document.getElementById("cmd-" + selected.value)?.scrollIntoView({block: "nearest"}))
}
onMounted(() => window.addEventListener("keydown", key))
onUnmounted(() => window.removeEventListener("keydown", key))
</script>

<template>
  <button class="icon-button" title="Commands (Ctrl/⌘ K)" aria-label="Commands" @click="show">⌘</button>
  <Teleport to="body">
    <AppDialog v-model:open="open" size="medium" labelledby="commands-title" @close="closed">
      <div class="row spread">
        <h2 id="commands-title">{{ preview ? "Diagnostics" : "Commands" }}</h2>
        <button class="icon-button" aria-label="Close" @click="open = false"><Icon name="close" /></button>
      </div>
      <template v-if="preview">
        <pre aria-live="polite">{{ preview }}</pre>
        <div v-if="preview.startsWith('{')" class="row">
          <CopyButton :get-text="() => preview" />
          <button class="primary" @click="download('diagnostics.json', preview, 'application/json')">Download JSON</button>
        </div>
      </template>
      <template v-else>
        <input v-model="query" autofocus aria-label="Find a command or chat" placeholder="Find a command or chat" @keydown="navigate" />
        <div class="commands">
          <button v-for="(row, i) in rows" :id="'cmd-' + i" :key="i" :disabled="row.disabled"
            :class="{chosen: selected === i}" @click="choose(i)">{{ row.label }}</button>
          <p v-if="!rows.length">No matching commands or chats.</p>
        </div>
      </template>
    </AppDialog>
  </Teleport>
</template>

<style scoped>
.commands { overflow: auto; scrollbar-gutter: stable; margin-top: 12px }
.commands button { display: block; width: 100%; padding: 12px; text-align: left; overflow-wrap: anywhere }
.chosen { background: var(--edge) }
pre { white-space: pre-wrap; overflow-wrap: anywhere }
</style>
