<script setup lang="ts">
import {computed, inject} from "vue"
import {StoreKey} from "../store/types"
import Icon from "../ui/Icon.vue"
import NotificationBell from "../ui/NotificationBell.vue"
import CommandDialog from "./CommandDialog.vue"
import type {Command as MenuItem} from "../dialogs/session/menu-item"
import {attention} from "./attention"
import {useSidePanel} from "./panel-state"
import SessionTabs from "./SessionTabs.vue"

const emit = defineEmits<{"context-menu": [event: MouseEvent, items: MenuItem[]]}>()
const panel = useSidePanel()
const store = inject(StoreKey)!
// Phones show no tabs, so this button tells of the other chats.
const mark = computed(() => {
  if (!panel.narrow.value) return ""
  const marks = store.state.sessions.filter(({id}) => id !== store.state.activeId).map((session) => attention(session, store.state))
  return (["permission", "question", "done"] as const).find((each) => marks.includes(each)) ?? ""
})
const label = computed(() => mark.value ? {permission: "Chats, one needs permission", question: "Chats, one has a question", done: "Chats, one finished"}[mark.value] : "Chats")
</script>

<template>
  <header class="topbar">
    <button type="button" class="icon-button brand" id="panel-button" :aria-label="label"
      title="Chats" aria-controls="side-panel" :aria-expanded="panel.visible.value"
      @click="panel.show(!panel.visible.value)"><Icon name="bridge" /><span v-if="mark" class="dot" :class="mark" /></button>
    <div id="phone-title"></div>
    <SessionTabs @context-menu="(event, items) => emit('context-menu', event, items)" />
    <CommandDialog />
    <NotificationBell />
  </header>
</template>
