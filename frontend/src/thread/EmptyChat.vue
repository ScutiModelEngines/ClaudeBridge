<script setup lang="ts">
import {computed, inject, onMounted} from "vue"
import type {HistoryRow} from "../api/types"
import {shortDate} from "../lib/format"
import {useLastCount} from "../lib/last-count"
import {modelLabel, providerLabel} from "../lib/labels"
import {StoreKey, type SessionState} from "../store/types"
import {useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import {chatsInFolder} from "./recent-chats"
import {useSavedChats} from "./saved-chats"
import {ThreadKey} from "./types"

const STARTERS = [
  {icon: "search", label: "Explain this project", text: "Explain how this project is structured and where its main parts are."},
  {icon: "pulse", label: "Fix a bug", text: "Find the cause of this bug and fix it: "},
  {icon: "plus", label: "Add a feature", text: "Add this feature: "},
  {icon: "check", label: "Review my changes", text: "Review my uncommitted changes. List the problems, most serious first."}
]

const props = defineProps<{session: SessionState}>()
const store = inject(StoreKey)!
const thread = inject(ThreadKey)!
const dialogs = useDialogs()

const cwd = computed(() => props.session.meta.cwd ?? "")
const {rows: saved, failed, opening, load, resume} = useSavedChats()
const chats = computed(() => {
  const open = new Set(store.state.sessions.flatMap(({claude_session_id: id}) => id ? [id] : []))
  return chatsInFolder(saved.value ?? [], cwd.value, open)
})
const expected = useLastCount("recent", () => saved.value && chats.value.length)

onMounted(load)

function start(text: string) {
  const id = thread.sessionId
  if (id === null || !thread.composer) return
  const draft = thread.composer.read(id)
  const own = STARTERS.reduce((left, starter) => left.replace(starter.text.trimEnd(), ""), draft.text).trim() // a second pick replaces the first
  thread.composer.fill(id, {text: [own, text].filter(Boolean).join("\n"), files: draft.files})
  thread.composer.focus()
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
      <div class="empty-head">
        <h3 id="empty-recent">Recent chats</h3>
        <button type="button" class="empty-link" aria-haspopup="dialog" title="Show all saved conversations" @click="dialogs.open('new-session', {resume: true})">Show more</button>
      </div>
      <template v-if="!saved && !failed">
        <span class="sr-only" role="status">Loading recent chats…</span>
        <div v-for="n in Math.max(1, expected)" :key="n" class="empty-row" aria-hidden="true"><span class="skeleton-value" /><span class="empty-title"><span class="skeleton-value" /></span></div>
      </template>
      <button v-for="chat in chats" :key="chat.id" type="button" class="empty-row" :title="hint(chat)" :aria-busy="opening === chat.id || undefined"
        :disabled="!!opening && opening !== chat.id" @click="resume(chat.id)">
        <span v-if="opening === chat.id" class="spinner" aria-hidden="true"></span><Icon v-else name="clock" />
        <span class="empty-title">{{ chat.title }}</span>
        <time class="small muted">{{ shortDate(chat.modified) }}</time>
      </button>
      <p v-if="saved && !chats.length" class="muted empty-note">No earlier chats in this folder.</p>
      <p v-else-if="failed" class="muted empty-note">Could not load recent chats. <button type="button" class="empty-link" @click="load">Try again</button></p>
    </section>
  </div>
</template>
