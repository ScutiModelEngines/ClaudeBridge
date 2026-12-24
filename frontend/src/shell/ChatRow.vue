<script setup lang="ts">
import {computed, inject} from "vue"
import type {HistoryRow, SessionRow} from "../api/types"
import {shortDate} from "../lib/format"
import {providerLabel} from "../lib/labels"
import {StoreKey} from "../store/types"
import Icon from "../ui/Icon.vue"
import {attention} from "./attention"

// One line for an open chat (`session`) or a closed one (`saved`).
const props = defineProps<{session?: SessionRow; saved?: HistoryRow; picked?: boolean; selecting?: boolean; opening?: boolean}>()
const emit = defineEmits<{open: [event: MouseEvent]; menu: [event: MouseEvent]; close: []}>()
const store = inject(StoreKey)!

const row = computed(() => (props.session ?? props.saved)!)
const title = computed(() => row.value.title || "New chat")
const current = computed(() => row.value.id === store.state.activeId)
const busy = computed(() => props.opening || ["requesting", "streaming"].includes(props.session?.state ?? ""))
const mark = computed(() => document.getElementById("i-p-" + row.value.provider) ? "p-" + row.value.provider : "plug")
const note = computed(() => {
  if (!props.session) return
  if (props.session.state === "error") return {text: "Error", tone: "error"}
  const need = attention(props.session, store.state)
  return need ? {text: {permission: "Allow?", question: "Question", done: "Done"}[need], tone: need} : undefined
})
const when = computed(() => props.saved ? shortDate(props.saved.modified)
  : props.session?.display_activity ?? (props.session?.last_activity == null ? "" : shortDate(props.session.last_activity)))
const hint = computed(() => [title.value, row.value.cwd, providerLabel(row.value.provider, store.state.providers),
  props.saved ? "Closed. Opens in a new tab. If it is still open in a terminal, close it there first." : ""].filter(Boolean).join("\n"))
</script>

<template>
  <div class="chat-row" :data-selecting="selecting || undefined" :data-saved="saved ? '' : undefined" :data-picked="picked || undefined" :data-current="current || undefined">
    <button type="button" class="chat-open" :title="hint" :data-chat="row.id" :aria-current="current ? 'true' : undefined"
      :aria-pressed="selecting ? picked : undefined" :aria-busy="opening || undefined"
      @click="emit('open', $event)" @contextmenu.prevent.stop="emit('menu', $event)">
      <span class="chat-mark" :title="picked ? 'Unselect' : 'Select'"><span class="chat-box" aria-hidden="true"><Icon v-if="picked" name="check" /></span><span v-if="busy" class="spinner" role="img" :aria-label="opening ? 'Opening' : 'Working'" /><Icon v-else :name="mark" /></span>
      <span class="chat-row-title">{{ title }}</span>
      <span v-if="note" class="chat-note" :data-tone="note.tone">{{ note.text }}</span>
      <time v-else>{{ when }}</time>
    </button>
    <button v-if="session && !selecting" type="button" class="icon-button chat-close" :aria-label="`Close ${title}`" title="Close chat"
      @click="emit('close')"><Icon name="close" /></button>
  </div>
</template>
