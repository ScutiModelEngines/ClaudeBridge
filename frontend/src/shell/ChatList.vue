<script setup lang="ts">
import {computed, inject, onBeforeUnmount, onMounted, ref, watch} from "vue"
import type {HistoryRow, SessionRow} from "../api/types"
import {orderActions, type Command as MenuItem} from "../dialogs/session/menu-item"
import {providerLabel} from "../lib/labels"
import {pickListItem} from "../lib/list-selection"
import {FakeKey, StoreKey} from "../store/types"
import {useSavedChats} from "../thread/saved-chats"
import {askConfirm, useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import {renameRequest} from "./attention"
import {awaitedFolders, chatFolders, isFork, matchingFolders, removalText, shapesOf} from "./chat-list"
import ChatRow from "./ChatRow.vue"
import ChatRowSkeleton from "./ChatRowSkeleton.vue"
import {flip} from "./flip"
import {folderName, moveFolder, readShapes, saveShapes, toggleFolder, useLayout} from "./layout"
import {useSidePanel} from "./panel-state"
import {bindReorder} from "./reorder"

// Closed chats shown before "older": about ten in all, at least two in each folder.
const SAVED_SHOWN = 10
const SAVED_MIN = 2

const props = defineProps<{query: string; loading?: boolean; error?: string}>()
const emit = defineEmits<{"context-menu": [event: MouseEvent, items: MenuItem[]]; search: []}>()
const store = inject(StoreKey)!
const fake = inject(FakeKey, false)
const dialogs = useDialogs()
const panel = useSidePanel()
const layout = useLayout(fake)
const {rows: saved, failed, opening, load, resume, remove} = useSavedChats()
const list = ref<HTMLElement>()
const picked = ref(new Set<string>())
const expanded = ref(new Set<string>())
let anchor: string | undefined

const all = computed(() => chatFolders(store.state.sessions, saved.value ?? [], layout.folders))
const savedLimit = computed(() => Math.max(SAVED_MIN, Math.floor(SAVED_SHOWN / Math.max(1, all.value.length))))
const searching = computed(() => props.query.trim() !== "")
const selecting = computed(() => picked.value.size > 0)
const waiting = computed(() => props.loading || (!saved.value && !failed.value))
const shapes = readShapes(fake)
const folders = computed(() => waiting.value && !searching.value ? awaitedFolders(all.value, shapes).map((folder) =>
  ({...folder, shut: !selecting.value && layout.collapsed.has(folder.cwd)}))
: matchingFolders(all.value, props.query, (id) => providerLabel(id, store.state.providers)).map((folder) => {
  const shown = searching.value || expanded.value.has(folder.cwd) ? folder.saved : folder.saved.slice(0, savedLimit.value)
  // Matching and selectable rows stay reachable while searching or selecting.
  return {...folder, awaited: 0, saved: shown, older: folder.saved.length - shown.length, shut: !searching.value && !selecting.value && layout.collapsed.has(folder.cwd)}
}))
watch([all, savedLimit, waiting], () => { if (!waiting.value && saved.value) saveShapes(fake, shapesOf(all.value, savedLimit.value)) })
const rowIds = computed(() => folders.value.flatMap(({open, saved}) => [...open, ...saved].map(({id}) => id)))
const isOpen = (id: string) => store.state.sessions.some((session) => session.id === id)
const pickedOpen = computed(() => [...picked.value].filter(isOpen))
const deletes = computed(() => pickedOpen.value.length < picked.value.size)

// A chat closed here or elsewhere joins the closed ones, so the list is read again.
watch([panel.visible, () => store.state.sessions.map(({id}) => id).join()], ([visible]) => { if (visible) void load() }, {immediate: true})

watch(rowIds, (ids) => {
  const left = new Set(ids)
  if (anchor && !left.has(anchor)) anchor = undefined
  for (const id of picked.value) if (!left.has(id)) picked.value.delete(id)
})

// Moving a focused row drops its focus; give it back.
let focused: string | undefined
const order = computed(() => rowIds.value.join())
watch(order, () => { focused = (document.activeElement as HTMLElement | null)?.dataset.chat }, {flush: "pre"})
watch(order, () => {
  if (!focused || (document.activeElement as HTMLElement | null)?.dataset.chat === focused) return
  const row = list.value?.querySelector<HTMLElement>(`[data-chat="${CSS.escape(focused)}"]`)
  if (row) row.focus()
  else emit("search")
}, {flush: "post"})

const cwds = () => all.value.map(({cwd}) => cwd)
const reorder = (source: string, target: string, position: string) => void flip(list.value, () => moveFolder(fake, cwds(), source, target, position))
let unbind = () => {}
onMounted(() => {
  unbind = bindReorder(list.value!, "y", (source, target, position) => {
    if (target !== null && position !== null) reorder(source, target, position)
  })
})
onBeforeUnmount(() => unbind())

const closeSheet = () => { if (panel.sheetOpen.value) panel.show(false) }
function open(id: string) {
  store.actions.select(id)
  closeSheet()
}
async function openSaved({id}: HistoryRow) {
  if (await resume(id)) closeSheet()
}
function pick(id: string, {ctrlKey, metaKey, shiftKey}: Partial<MouseEvent> = {}) {
  anchor = pickListItem(picked.value, rowIds.value, id, anchor, {ctrlKey: ctrlKey || metaKey || !shiftKey, shiftKey})
}
function onOpen(event: MouseEvent, id: string, openRow: () => unknown) {
  const box = event.target instanceof Element && event.target.closest(".chat-mark")
  if (box || event.ctrlKey || event.metaKey || event.shiftKey || selecting.value) pick(id, event)
  else openRow()
}
function close(id: string) {
  store.actions.select(id)
  dialogs.open("end-session")
}
const newChat = (cwd?: string) => dialogs.open("new-session", {folder: cwd})

function selectAll() {
  for (const id of rowIds.value) picked.value.add(id)
}
function clear() {
  picked.value.clear()
  anchor = undefined
}
function onKeydown(event: KeyboardEvent) {
  if (event.key === "Escape" && selecting.value) {
    event.preventDefault()
    event.stopPropagation()
    clear()
  } else if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a") {
    event.preventDefault()
    selectAll()
  }
}

async function removeChats(ids: Set<string>) {
  const gone = [...ids].filter((id) => !isOpen(id))
  const done = await askConfirm({
    ...removalText(ids.size - gone.length, gone.length),
    run: async () => {
      for (const id of gone) {
        ids.delete(id)
        picked.value.delete(id)
      }
      if (gone.length) void remove(gone.splice(0))
      for (const id of ids) {
        if (isOpen(id)) {
          await store.actions.closeSession(id)
          try { sessionStorage.removeItem((fake ? "bridge-demo-draft:" : "bridge-draft:") + id) } catch { /* no storage */ }
        }
        ids.delete(id)
        picked.value.delete(id)
      }
    },
  })
  if (!done) return
  if (!store.state.sessions.length) panel.show(false)
  else if (panel.visible.value) emit("search")
}
const removePicked = () => removeChats(new Set(picked.value))
const closePicked = () => removeChats(new Set(pickedOpen.value))

const pickItem = (id: string): MenuItem => [picked.value.has(id) ? "Unselect" : "Select", () => pick(id)]
const pickedItems = (): MenuItem[] => selecting.value ? [
  ["Clear selection", clear],
  ...(pickedOpen.value.length ? [["Close selected chats", closePicked] as MenuItem] : []),
  ...(deletes.value ? [["Delete selected chats", removePicked] as MenuItem] : [])] : []

const chatMenu = (event: MouseEvent, {id}: SessionRow) => emit("context-menu", event, [
  ["Open chat", () => open(id)],
  ["Rename chat", () => { store.actions.select(id); renameRequest.value++ }],
  pickItem(id),
  ["Close chat", () => close(id)], ...pickedItems()])
const savedMenu = (event: MouseEvent, chat: HistoryRow) => emit("context-menu", event, [
  ["Open chat", () => openSaved(chat)],
  pickItem(chat.id),
  ["Delete conversation", () => removeChats(new Set([chat.id]))], ...pickedItems()])
const folderMenu = (event: MouseEvent, cwd: string) => emit("context-menu", event, [
  ...orderActions(cwds(), cwd, reorder),
  [layout.collapsed.has(cwd) ? "Expand folder" : "Collapse folder", () => toggleFolder(fake, cwd)],
  ["New chat here", () => newChat(cwd)]])
const listMenu = (event: MouseEvent) => emit("context-menu", event, [
  ["New chat", () => newChat()],
  ["Search chats", () => emit("search")],
  ["Select all shown", selectAll, !rowIds.value.length],
  ...pickedItems()])

defineExpose({picked, pickedOpen, deletes, clear, closePicked, removePicked})
</script>

<template>
  <nav ref="list" class="chat-list" aria-label="Chats by folder" @keydown="onKeydown" @contextmenu.prevent.stop="listMenu">
    <section v-for="folder in folders" :key="folder.cwd" class="chat-folder" :data-drop-id="folder.cwd" :data-position-key="folder.cwd">
      <button type="button" class="chat-folder-name" draggable="true" :data-drag-id="folder.cwd" :title="folder.cwd" :aria-expanded="!folder.shut"
        @click="toggleFolder(fake, folder.cwd)" @contextmenu.prevent.stop="folderMenu($event, folder.cwd)">
        <span>{{ folderName(folder.cwd) }}</span><Icon name="chevron" />
      </button>
      <div class="fold" :data-shut="folder.shut">
        <div :inert="folder.shut">
          <ChatRow v-for="session in folder.open" :key="session.id" :session="session" :picked="picked.has(session.id)" :selecting="selecting"
            :thread="isFork(session, folder.open)" @open="onOpen($event, session.id, () => open(session.id))" @menu="chatMenu($event, session)" @close="close(session.id)" />
          <ChatRow v-for="chat in folder.saved" :key="chat.id" :saved="chat" :opening="opening === chat.id" :picked="picked.has(chat.id)" :selecting="selecting"
            @open="onOpen($event, chat.id, () => openSaved(chat))" @menu="savedMenu($event, chat)" />
          <ChatRowSkeleton v-for="n in folder.awaited" :key="n" />
          <button v-if="folder.older" type="button" class="chat-more" @click="expanded.add(folder.cwd)">{{ folder.older }} older</button>
        </div>
      </div>
    </section>
    <template v-if="waiting">
      <span class="sr-only" role="status">Loading chats…</span>
      <template v-if="!folders.some(({awaited}) => awaited)"><ChatRowSkeleton v-for="n in 3" :key="n" /></template>
    </template>
    <p v-else-if="failed" class="muted chat-none">Could not load closed chats. <button type="button" class="chat-retry" @click="load">Try again</button></p>
    <p v-else-if="!folders.length" class="muted chat-none" role="status">{{ error || (searching ? "No matching chats." : "No chats yet.") }}</p>
  </nav>
</template>
