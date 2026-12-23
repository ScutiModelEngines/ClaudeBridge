<script setup lang="ts">
import {onMounted, ref} from "vue"
import Icon from "../ui/Icon.vue"
import ThemeButton from "../ui/ThemeButton.vue"
import ActivityPanel from "./ActivityPanel.vue"
import type {Command as MenuItem} from "../dialogs/session/menu-item"
import {useSidePanel, type PanelMode} from "./panel-state"
import SessionList from "./SessionList.vue"
import {underline} from "./underline"

defineProps<{loading?: boolean; error?: string; searchOpen?: boolean}>()
const emit = defineEmits<{
  "stop-bridge": [button: HTMLButtonElement]
  "restart-bridge": [button: HTMLButtonElement]
  "update-bridge": [button: HTMLButtonElement]
  "context-menu": [event: MouseEvent, items: MenuItem[]]
  "search-chat": []
}>()
const panel = useSidePanel()
const tabs: {id: PanelMode; label: string}[] = [{id: "sessions", label: "Sessions"}, {id: "activity", label: "Activity"}]
const list = ref<InstanceType<typeof SessionList>>()
const footer = ref<HTMLElement>()
const bar = ref<HTMLElement>()
const stop = ref<HTMLButtonElement>()
const restart = ref<HTMLButtonElement>()
const update = ref<HTMLButtonElement>()
const selectButton = ref<HTMLButtonElement>()
let line: ReturnType<typeof underline> | undefined
onMounted(() => { line = underline(bar.value!, () => [...footer.value!.querySelectorAll<HTMLElement>(".icon-button")]) })

function forward(event: MouseEvent, items: MenuItem[]) {
  emit("context-menu", event, items)
}

function clearSelection() {
  list.value?.clear()
  selectButton.value?.focus()
}

function onTabKey(event: KeyboardEvent, index: number) {
  if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return
  const other = (index + 1) % tabs.length
  const target = ({ArrowLeft: other, ArrowRight: other, Home: 0, End: tabs.length - 1} as Record<string, number>)[event.key]
  if (target === undefined) return
  event.preventDefault()
  panel.switchTo(tabs[target].id)
  document.getElementById(tabs[target].id + "-tab")?.focus()
}
</script>

<template>
  <Teleport defer to="#environment-sheet" :disabled="!panel.narrow.value">
    <aside class="side-panel" id="side-panel" aria-label="Sessions and activity" :hidden="!panel.visible.value">
      <div class="side-panel-header row">
        <div id="side-panel-tabs" role="tablist" aria-label="Side panel view">
          <button v-for="(tab, index) in tabs" :key="tab.id" type="button" :id="tab.id + '-tab'" role="tab" :aria-controls="tab.id"
            :aria-selected="panel.mode.value === tab.id" :tabindex="panel.mode.value === tab.id ? 0 : -1"
            @click="panel.switchTo(tab.id)" @keydown="onTabKey($event, index)">{{ tab.label }}</button>
        </div>
        <button type="button" class="icon-button modal-close sheet-close" id="close-sheet" aria-label="Close side panel"
          @click="panel.show(false)"><Icon name="close" /></button>
      </div>
      <SessionList v-show="panel.mode.value === 'sessions'" ref="list" :loading="loading" :error="error" @context-menu="forward" />
      <ActivityPanel v-show="panel.mode.value === 'activity'" :search-open="searchOpen"
        @search-chat="emit('search-chat')" />
      <footer ref="footer" class="side-panel-footer row" role="group" aria-label="Bridge controls" data-slide=""
        @pointermove="line?.move($event)" @pointerleave="line?.leave()">
        <button ref="update" type="button" class="icon-button update-bridge" aria-label="Update ClaudeBridge" title="Update ClaudeBridge"
          @click="emit('update-bridge', update!)"><Icon name="update" /></button>
        <button ref="restart" type="button" class="icon-button restart-bridge" aria-label="Restart bridge" title="Restart bridge"
          @click="emit('restart-bridge', restart!)"><Icon name="retry" /></button>
        <button ref="stop" type="button" class="icon-button stop-bridge" aria-label="Stop bridge" title="Stop bridge"
          @click="emit('stop-bridge', stop!)"><Icon name="power" /></button>
        <ThemeButton />
        <div v-show="panel.mode.value === 'sessions'" class="row session-list-heading" id="session-selection" role="group"
          aria-label="Session selection">
          <button ref="selectButton" type="button" class="icon-button" id="sessions-select-all" aria-label="Select all sessions"
            title="Select all sessions" :disabled="!list?.matches" @click="list?.selectAll()"><Icon name="select-all" /></button>
          <button type="button" class="icon-button" id="sessions-clear" aria-label="Clear selection" title="Clear selection"
            :hidden="!list?.selecting" @click="clearSelection"><Icon name="close" /></button>
          <button type="button" class="icon-button error" id="sessions-delete" aria-label="Delete selected sessions"
            title="Delete selected sessions" :hidden="!list?.selecting" @click="list?.removePicked()"><Icon name="trash" /></button>
        </div>
        <span ref="bar" class="bar-indicator" data-edge="bottom" aria-hidden="true" />
      </footer>
    </aside>
  </Teleport>
</template>
