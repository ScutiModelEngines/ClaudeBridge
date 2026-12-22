<script setup lang="ts">
import {computed, inject, onBeforeUnmount, onMounted, ref, watch} from "vue"
import type {SessionRow as Row} from "../api/types"
import {providerLabel} from "../lib/labels"
import {pickListItem} from "../lib/list-selection"
import {FakeKey, StoreKey, type Store} from "../store/types"
import {askConfirm, useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import {renameRequest} from "./attention"
import {flip} from "./flip"
import {folderKeys, folderName, groupByFolder, moveFolder, toggleFolder, useLayout} from "./layout"
import {orderActions, type Command as MenuItem} from "../dialogs/session/menu-item"
import {useSidePanel} from "./panel-state"
import {bindReorder} from "./reorder"
import SessionRow from "./SessionRow.vue"

const props = defineProps<{loading?: boolean; error?: string}>()
const emit = defineEmits<{"context-menu": [event: MouseEvent, items: MenuItem[]]}>()
const store = inject(StoreKey) as Store
const fake = inject(FakeKey, false)
const dialogs = useDialogs()
const panel = useSidePanel()
const layout = useLayout(fake)
const rows = ref<HTMLElement>()
const search = ref<HTMLInputElement>()
const query = ref("")
const picked = ref(new Set<string>())
let anchor: string | undefined

const shown = computed(() => {
  const text = query.value.trim().toLowerCase()
  return store.state.sessions.filter((session) => !text
    || [session.title, session.cwd, providerLabel(session.provider, store.state.providers)].some((value) => value?.toLowerCase().includes(text)))
})
const selecting = computed(() => picked.value.size > 0)

type Node = {key: string; cwd: string; count: number; shut: boolean} | {key: string; session: Row}
const nodes = computed(() => {
  const groups = groupByFolder(shown.value)
  return folderKeys(shown.value, layout).flatMap((cwd): Node[] => {
    const items = groups.get(cwd)!
    const grouped = groups.size > 1
    // Keep all matching rows reachable while searching or selecting.
    const shut = grouped && !query.value.trim() && !selecting.value && layout.collapsed.has(cwd)
    const header: Node[] = grouped ? [{key: "folder:" + cwd, cwd, count: items.length, shut}] : []
    return shut ? header : [...header, ...items.map((session) => ({key: "session:" + session.id, session}))]
  })
})

watch(shown, (list) => {
  const ids = new Set(list.map(({id}) => id))
  if (anchor && !ids.has(anchor)) anchor = undefined
  for (const id of picked.value) if (!ids.has(id)) picked.value.delete(id)
})

// Moving a focused row drops its focus; give it back.
const order = computed(() => nodes.value.map(({key}) => key).join("\n"))
let focused: string | undefined
watch(order, () => { focused = (document.activeElement as HTMLElement | null)?.dataset.session }, {flush: "pre"})
watch(order, () => {
  if (!focused || (document.activeElement as HTMLElement | null)?.dataset.session === focused) return
  const row = rows.value?.querySelector<HTMLElement>(`[data-session="${CSS.escape(focused)}"]`)
  ;(row ?? search.value)?.focus()
}, {flush: "post"})

function reorder(source: string, target: string, position: string) {
  flip(rows.value, () => moveFolder(fake, store.state.sessions, source, target, position))
}

let unbind = () => {}
onMounted(() => {
  unbind = bindReorder(rows.value!, "y", (source, target, position) => {
    if (target !== null && position !== null) reorder(source, target, position)
  })
})
onBeforeUnmount(() => unbind())

function open(id: string) {
  store.actions.select(id)
  if (panel.sheetOpen.value) panel.show(false)
}

function onRow(event: MouseEvent, id: string) {
  if (event.ctrlKey || event.metaKey || event.shiftKey || selecting.value) {
    const ids = nodes.value.flatMap((node) => "session" in node ? [node.session.id] : [])
    anchor = pickListItem(picked.value, ids, id, anchor, event)
  } else open(id)
}

function selectAll() {
  for (const {id} of shown.value) picked.value.add(id)
}

function clear() {
  picked.value.clear()
  anchor = undefined
}

function onKeydown(event: KeyboardEvent) {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a") {
    event.preventDefault()
    selectAll()
  }
}

async function removePicked() {
  const ids = new Set(picked.value)
  const done = await askConfirm({
    title: ids.size === 1 ? "Delete session?" : `Delete ${ids.size} sessions?`,
    text: "Saved Claude conversation files stay on disk.",
    label: "Delete",
    run: async () => {
      for (const id of ids) {
        if (store.state.sessions.some((session) => session.id === id)) {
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
  else if (panel.visible.value && panel.mode.value === "sessions") search.value?.focus()
}

function newSession() {
  dialogs.open("new-session")
}

function sessionMenu(event: MouseEvent, id: string) {
  emit("context-menu", event, [["Open session", () => open(id)],
    ["Rename session", () => { store.actions.select(id); renameRequest.value++ }],
    ["Close session", () => { store.actions.select(id); dialogs.open("end-session") }]])
}

function folderMenu(event: MouseEvent, cwd: string) {
  emit("context-menu", event, [
    ...orderActions(folderKeys(store.state.sessions, layout), cwd, reorder),
    ["Toggle folder", () => toggleFolder(fake, cwd)],
    ["New session", newSession]])
}

defineExpose({selecting, matches: computed(() => shown.value.length), selectAll, clear, removePicked})
</script>

<template>
  <div class="session-list" id="sessions" role="tabpanel" aria-labelledby="sessions-tab">
    <div class="row session-search-row">
      <input ref="search" v-model="query" type="search" id="session-search" placeholder="Search sessions"
        aria-label="Search sessions" autocomplete="off">
      <button type="button" class="icon-button primary" id="new-button" aria-label="New session" title="New session"
        @click="newSession"><Icon name="plus" /></button>
    </div>
    <div id="session-rows" ref="rows" @keydown="onKeydown">
      <template v-for="node in nodes" :key="node.key">
        <button v-if="'cwd' in node" type="button" class="tab-group row-group" draggable="true" :data-drag-id="node.cwd"
          :data-drop-id="node.cwd" :data-position-key="node.key" :title="node.cwd" :aria-expanded="!node.shut"
          :aria-label="`${folderName(node.cwd)}, ${node.count} sessions`" @click="toggleFolder(fake, node.cwd)"
          @contextmenu.prevent.stop="folderMenu($event, node.cwd)">
          <Icon name="chevron" extra="chevron" /><span class="tab-group-name">{{ folderName(node.cwd) }}</span><span class="tab-group-count">{{ node.count }}</span>
        </button>
        <SessionRow v-else :session="node.session" :picked="picked.has(node.session.id)" :selecting="selecting"
          @click="onRow($event, node.session.id)" @contextmenu.prevent.stop="sessionMenu($event, node.session.id)" />
      </template>
    </div>
    <p class="small muted result-note" id="sessions-empty" role="status" :hidden="shown.length > 0"
      :data-loading="props.loading ? '' : undefined">{{ loading ? "Loading sessions…" : error || (query.trim() ? "No matching sessions." : "No sessions yet.") }}</p>
  </div>
</template>
