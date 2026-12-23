<script lang="ts">
import {ref} from "vue"
import type {HistoryRow} from "../api/types"

// Kept between tabs, so the next empty chat shows its list at once.
const saved = ref<HistoryRow[]>()
</script>

<script setup lang="ts">
import {computed, inject, onMounted} from "vue"
import {clock, dateOf} from "../lib/format"
import {modelLabel, providerLabel} from "../lib/labels"
import {StoreKey, TransportKey, type SessionState} from "../store/types"
import Icon from "../ui/Icon.vue"
import {toastError} from "../ui/toasts"
import {chatsInFolder} from "./recent-chats"
import {ThreadKey} from "./types"

const STARTERS = [
  {icon: "search", label: "Explain this project", text: "Explain how this project is structured and where its main parts are."},
  {icon: "pulse", label: "Fix a bug", text: "Find the cause of this bug and fix it: "},
  {icon: "plus", label: "Add a feature", text: "Add this feature: "},
  {icon: "check", label: "Review my changes", text: "Review my uncommitted changes. List the problems, most serious first."}
]

const props = defineProps<{session: SessionState}>()
const store = inject(StoreKey)!
const api = inject(TransportKey)!
const thread = inject(ThreadKey)!

const cwd = computed(() => props.session.meta.cwd ?? "")
const failed = ref(false)
const opening = ref<string>()
const chats = computed(() => {
  const open = new Set(store.state.sessions.flatMap(({claude_session_id: id}) => id ? [id] : []))
  return chatsInFolder(saved.value ?? [], cwd.value, open)
})

async function load() {
  failed.value = false
  try {
    saved.value = await api.listHistory()
  } catch {
    failed.value = !saved.value
  }
}
onMounted(load)

function start(text: string) {
  const id = thread.sessionId
  if (id === null || !thread.composer) return
  const draft = thread.composer.read(id)
  const own = STARTERS.reduce((left, starter) => left.replace(starter.text.trimEnd(), ""), draft.text).trim() // a second pick replaces the first
  thread.composer.fill(id, {text: [own, text].filter(Boolean).join("\n"), files: draft.files})
  thread.composer.focus()
}

async function resume(id: string) {
  if (opening.value) return
  opening.value = id
  try {
    await store.actions.createSession({resume: id})
  } catch (failure) {
    toastError(failure)
  } finally {
    opening.value = undefined
  }
}

const when = (seconds: number) => {
  const date = dateOf(seconds)
  const now = new Date()
  if (date.toDateString() === now.toDateString()) return clock(seconds)
  return date.toLocaleDateString(undefined, {month: "short", day: "numeric", year: date.getFullYear() === now.getFullYear() ? undefined : "numeric"})
}
const hint = ({title, provider, model}: HistoryRow) => [title,
  [providerLabel(provider, store.state.providers), model && modelLabel(store.state.providers, provider, model)].filter(Boolean).join(" · "),
  "Opens in a new tab. If it is still open in a terminal, close it there first."].join("\n")
</script>

<template>
  <div class="empty-chat">
    <div class="empty-starters" role="group" aria-label="Start with">
      <button v-for="{icon, label, text} in STARTERS" :key="label" type="button" :title="text" @click="start(text)"><Icon :name="icon" />{{ label }}</button>
    </div>
    <section aria-labelledby="empty-recent">
      <h3 id="empty-recent">Recent chats</h3>
      <div v-if="!saved && !failed" class="skeleton" role="status"><span class="sr-only">Loading recent chats…</span><i v-for="n in 3" :key="n"></i></div>
      <button v-for="chat in chats" :key="chat.id" type="button" class="empty-row" :title="hint(chat)" :aria-busy="opening === chat.id || undefined"
        :disabled="!!opening && opening !== chat.id" @click="resume(chat.id)">
        <span v-if="opening === chat.id" class="spinner" aria-hidden="true"></span><Icon v-else name="clock" />
        <span class="empty-title">{{ chat.title }}</span>
        <time class="small muted">{{ when(chat.modified) }}</time>
      </button>
      <p v-if="saved && !chats.length" class="muted empty-note">No earlier chats in this folder.</p>
      <p v-else-if="failed" class="muted empty-note">Could not load recent chats. <button type="button" class="empty-retry" @click="load">Try again</button></p>
    </section>
  </div>
</template>
