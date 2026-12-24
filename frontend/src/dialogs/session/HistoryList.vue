<script setup lang="ts">
import {inject, onMounted, reactive, ref} from "vue"
import type {HistoryRow, Transport} from "../../api/types"
import type {Store} from "../../store/types"
import {StoreKey, TransportKey} from "../../store/types"
import {modelLabel, providerLabel} from "../../lib/labels"
import {pickListItem} from "../../lib/list-selection"
import {askConfirm} from "../../ui/dialogs"
import {narrow} from "../../ui/narrow"
import Icon from "../../ui/Icon.vue"
import {queueHistoryDelete} from "./task-note"

// Saved conversations, newest first. Ctrl-click picks one at a time, Ctrl+Shift-click (or Shift-click) a range.
const props = defineProps<{busy: boolean; opening?: string}>()
const emit = defineEmits<{resume: [id: string]}>()
const store = inject(StoreKey) as Store
const api = inject(TransportKey) as Transport

const rows = ref<HistoryRow[]>([])
const loaded = ref(false)
const failed = ref(false)
const picked = reactive(new Set<string>())
let anchor: string | undefined
const slide = reactive({visible: false, instant: false, top: 0, height: 0})

async function load() {
  failed.value = false
  try {
    const list = await api.listHistory()
    picked.clear()
    anchor = undefined
    rows.value = [...list].sort((a, b) => (b.modified ?? 0) - (a.modified ?? 0))
    loaded.value = true
  } catch {
    failed.value = !loaded.value // the form stays usable without the list
  }
}
onMounted(load)

const hasIcon = (provider: string) => !!document.getElementById("i-p-" + provider)

function onRow(event: MouseEvent, entry: HistoryRow) {
  if (props.busy) return
  if (event.ctrlKey || event.metaKey || event.shiftKey || picked.size) {
    anchor = pickListItem(picked, rows.value.map(({id}) => id), entry.id, anchor, event)
    return
  }
  emit("resume", entry.id)
}

function remove(ids: string[]) {
  for (const id of ids) picked.delete(id)
  rows.value = rows.value.filter(({id}) => !ids.includes(id))
  anchor = undefined
  queueHistoryDelete(api, ids, () => void load())
}

// As "D and a number" in cli.bat: to the Recycle Bin, after a confirmation.
function confirmOne(entry: HistoryRow) {
  void askConfirm({title: "Delete conversation?", text: entry.title + " moves to the Recycle Bin.", label: "Delete",
    run: async () => remove([entry.id])})
}
function confirmPicked() {
  const ids = [...picked]
  void askConfirm({
    title: ids.length === 1 ? "Delete conversation?" : "Delete " + ids.length + " conversations?",
    text: ids.length === 1 ? "It moves to the Recycle Bin." : "They move to the Recycle Bin.",
    label: "Delete",
    run: async () => remove(ids),
  })
}
function toggleAll() {
  if (picked.size === rows.value.length) picked.clear()
  else for (const {id} of rows.value) picked.add(id)
}
function onKeydown(event: KeyboardEvent) {
  if (!(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== "a") return
  event.preventDefault()
  for (const {id} of rows.value) picked.add(id)
}

// One hover highlight slides over the whole row; it rests on the last row through the gaps.
function onPointerover(event: PointerEvent) {
  if (event.pointerType === "touch" || !(event.target instanceof Element)) return
  const item = event.target.closest<HTMLElement>(".history-item")
  if (!item) return
  const showing = slide.visible
  Object.assign(slide, {top: item.offsetTop, height: item.offsetHeight, visible: true, instant: !showing})
  if (!showing) requestAnimationFrame(() => requestAnimationFrame(() => { slide.instant = false }))
}
</script>

<template>
  <section class="history" aria-label="Earlier conversations">
    <p class="small muted">Pick a conversation saved by the terminal. It continues with the folder, provider and model it used; if that provider is down, Codex or Claude takes over. Close its terminal tab first: two sessions on one conversation overwrite each other.</p>
    <div class="history-bar row" id="cli-bar" :hidden="!rows.length">
      <span class="small muted" id="cli-hint">{{ opening ? "Opening the conversation…" : picked.size ? picked.size + (picked.size === 1 ? " conversation selected" : " conversations selected") : narrow ? "" : "Ctrl-click picks several, Ctrl+Shift-click a range." }}</span>
      <button type="button" id="cli-all" @click="toggleAll">{{ picked.size === rows.length ? "Select none" : "Select all" }}</button>
      <button type="button" class="error" id="cli-delete" :hidden="!picked.size" @click="confirmPicked">Delete {{ picked.size }}</button>
    </div>
    <div id="cli-list" :data-selecting="picked.size ? '' : undefined" :data-opening="opening ? '' : undefined" @keydown="onKeydown" @pointerover="onPointerover" @pointerleave="slide.visible = false">
      <div v-if="!loaded && !failed" class="skeleton" aria-hidden="true"><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div>
      <span class="history-indicator" :class="{visible: slide.visible}" aria-hidden="true"
        :style="{transform: `translateY(${slide.top}px)`, height: slide.height + 'px', transition: slide.instant ? 'none' : undefined}"></span>
      <div v-for="entry in rows" :key="entry.id" class="history-item" :data-selected="picked.has(entry.id) ? '' : undefined" :data-opening="opening === entry.id ? '' : undefined">
        <button type="button" class="history-row" :aria-pressed="picked.has(entry.id)" @click="onRow($event, entry)">
          <span>{{ entry.title }}</span>
          <span class="history-model small muted">
            <template v-if="!entry.provider && !entry.model">Provider unknown</template>
            <template v-else>
              <Icon v-if="entry.provider && hasIcon(entry.provider)" :name="'p-' + entry.provider" />
              <span class="history-provider">{{ entry.provider ? providerLabel(entry.provider, store.state.providers) : "Unknown provider" }}</span>
              <span v-if="entry.model" class="history-tier">{{ modelLabel(store.state.providers, entry.provider, entry.model) }}</span>
            </template>
          </span>
          <span class="small muted mono">{{ entry.cwd }}</span>
        </button>
        <button type="button" class="icon-button history-delete" title="Move to the Recycle Bin"
          :aria-label="'Delete conversation: ' + entry.title" :disabled="opening === entry.id" :aria-busy="opening === entry.id"
          @click="confirmOne(entry)"><Icon name="close" /><span v-if="opening === entry.id" class="spinner"></span></button>
      </div>
    </div>
    <p class="small muted" id="cli-empty" :hidden="!failed && (!loaded || rows.length > 0)">{{ failed ? "Could not load earlier conversations." : "No earlier conversations found." }}</p>
  </section>
</template>
