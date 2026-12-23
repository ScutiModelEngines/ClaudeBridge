<script setup lang="ts">
import {computed, inject, nextTick, onBeforeUnmount, onMounted, ref, watch} from "vue"
import {FakeKey, StoreKey, type Store} from "../store/types"
import {useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import {renameRequest} from "./attention"
import {flip} from "./flip"
import {activeTabKey, saveLayout, useLayout} from "./layout"
import {orderActions, type Command as MenuItem} from "../dialogs/session/menu-item"
import {openNewChat, tabSessions} from "./new-chats"
import {useSidePanel} from "./panel-state"
import {bindReorder, type Drop} from "./reorder"
import SessionTab from "./SessionTab.vue"
import {moveTab, pruneGroups, tabItems, ungroup, ungroupAll} from "./tab-layout"

const emit = defineEmits<{"context-menu": [event: MouseEvent, items: MenuItem[]]}>()
const store = inject(StoreKey) as Store
const fake = inject(FakeKey, false)
const dialogs = useDialogs()
const panel = useSidePanel()
const layout = useLayout(fake)
const list = ref<HTMLElement>()
const sessions = computed(() => tabSessions(store.state))
const items = computed(() => [...tabItems(sessions.value, layout)])
const openNew = () => openNewChat(store, () => dialogs.open("new-session"))

const drop: Drop = (source, target, position, leave) => {
  flip(list.value, () => moveTab(fake, sessions.value, source, target, position, leave))
}

// Saves the shown order and the focused tab, so a restart reopens the same strip.
watch(() => [items.value.flatMap(([, tabs]) => tabs.map(({id}) => id)).join(), store.state.activeId], () => {
  if (!store.state.sessions.length) return
  pruneGroups(fake, store.state.sessions)
  const shown = items.value.flatMap(([, tabs]) => tabs.map(({id}) => id))
  if (shown.join() !== layout.tabs.join()) {
    layout.tabs = shown
    saveLayout(fake)
  }
  if (store.state.activeId !== null) {
    try { localStorage.setItem(activeTabKey(fake), store.state.activeId) } catch { /* private mode */ }
  }
}, {immediate: true})

// The indicator follows the hovered tab, else the keyboard-focused one, else the active one.
let hovered: Element | null = null
function placeIndicator() {
  const node = list.value
  if (!node) return
  const focused = document.activeElement
  const tab = (hovered?.isConnected ? hovered : null)
    ?? (focused && node.contains(focused) && focused.matches(":focus-visible") ? focused.closest(".tab") : null)
    ?? node.querySelector(".tab[data-active]")
  if (!tab) return node.style.setProperty("--tab-indicator-opacity", "0")
  const box = node.getBoundingClientRect()
  const rect = tab.getBoundingClientRect()
  node.style.setProperty("--tab-indicator-x", `${rect.left - box.left + node.scrollLeft}px`)
  node.style.setProperty("--tab-indicator-y", `${rect.top - box.top + node.scrollTop}px`)
  node.style.setProperty("--tab-indicator-w", `${rect.width}px`)
  node.style.setProperty("--tab-indicator-h", `${rect.height}px`)
  node.style.setProperty("--tab-indicator-opacity", "1")
}
function onOver(event: PointerEvent) {
  if (event.pointerType === "touch") return
  const tab = (event.target as Element).closest(".tab")
  if (!tab || tab === hovered) return
  hovered = tab
  placeIndicator()
}
function onLeave() {
  if (!hovered) return
  hovered = null
  placeIndicator()
}

function onFocusOut() {
  requestAnimationFrame(placeIndicator)
}

function fit() {
  const node = list.value
  if (!node) return
  delete node.dataset.compact
  // Measure the tabs themselves: scrollWidth also counts the indicator and tabs mid-animation.
  const tabs = node.querySelectorAll<HTMLElement>(":scope > .tab, :scope > .tab-stack")
  const first = tabs[0]
  const last = tabs[tabs.length - 1]
  if (first && last.offsetLeft + last.offsetWidth - first.offsetLeft > node.clientWidth + 1) node.dataset.compact = ""
  node.querySelector("[data-active]")?.scrollIntoView({block: "nearest", inline: "nearest"})
  placeIndicator()
}

const signature = computed(() => JSON.stringify([store.state.activeId, items.value.map(([key, tabs]) =>
  [key, tabs.map(({id, title}) => [id, store.state.byId[id]?.meta.title ?? title])])]))

// Moving a tab between groups remounts it; give focus back.
let focused: string | undefined
watch(signature, () => { focused = document.activeElement?.closest<HTMLElement>("#tab-list .tab")?.dataset.session }, {flush: "pre"})
watch(signature, () => {
  if (focused && document.activeElement === document.body) {
    list.value?.querySelector<HTMLElement>(`.tab[data-session="${CSS.escape(focused)}"] .tab-select`)?.focus({preventScroll: true})
  }
  fit()
}, {flush: "post"})

let cleanup = () => {}
onMounted(() => {
  const observer = new ResizeObserver(fit)
  observer.observe(list.value!)
  const unbind = bindReorder(list.value!, "x", drop)
  cleanup = () => { observer.disconnect(); unbind() }
  nextTick(fit)
})
onBeforeUnmount(() => cleanup())

function close(id: string) {
  store.actions.select(id)
  dialogs.open("end-session")
}
const newTab: MenuItem = ["New tab", openNew]

function tabMenu(event: MouseEvent, id: string) {
  const group = layout.groups.get(id)
  const open = () => {
    store.actions.select(id)
    if (panel.sheetOpen.value) panel.show(false)
  }
  emit("context-menu", event, [["Open session", open], newTab,
    ["Rename tab", () => { store.actions.select(id); renameRequest.value++ }],
    ["Close tab", () => close(id)],
    ...(group
      ? [["Remove from tab group", () => flip(list.value, () => ungroup(fake, store.state.sessions, id))] as MenuItem]
      : orderActions(items.value.map(([key]) => key), "tab:" + id, move)),
  ])
}

function move(source: string, target: string, position: "before" | "after") {
  drop(source, target, position, false)
}

function groupMenu(event: MouseEvent, key: string) {
  emit("context-menu", event, [...orderActions(items.value.map(([item]) => item), key, move), newTab,
    ["Ungroup tabs", () => flip(list.value, () => ungroupAll(fake, key.slice(6)))]])
}
</script>

<template>
  <nav class="tabs" id="tabs" aria-label="Open sessions" :hidden="!store.state.sessions.length">
    <div class="tab-list" id="tab-list" ref="list" @pointerover="onOver" @pointerleave="onLeave" @focusin="placeIndicator"
      @focusout="onFocusOut">
      <template v-for="[key, tabs] in items" :key="key">
        <div v-if="key.startsWith('group:')" class="tab-stack" role="group" aria-label="Grouped tabs"
          :data-position-key="key" :data-drop-id="key" @contextmenu.prevent.stop="groupMenu($event, key)">
          <button type="button" class="tab-handle" title="Move tab group" aria-label="Move tab group" :data-drag-id="key"
            draggable="true" @click="groupMenu($event, key)">⠿</button>
          <SessionTab v-for="session in tabs" :key="session.id" :session="session" @close="close" @menu="tabMenu" />
        </div>
        <SessionTab v-else :session="tabs[0]" @close="close" @menu="tabMenu" />
      </template>
    </div>
    <button type="button" class="icon-button" id="tab-new" aria-label="New session" title="New session"
      @click="openNew"><Icon name="plus" /></button>
  </nav>
</template>
