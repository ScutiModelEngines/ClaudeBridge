<script setup lang="ts">
import Icon from "../ui/Icon.vue"
import NotificationBell from "../ui/NotificationBell.vue"
import type {Command as MenuItem} from "../dialogs/session/menu-item"
import {useSidePanel} from "./panel-state"
import SessionTabs from "./SessionTabs.vue"

const emit = defineEmits<{"context-menu": [event: MouseEvent, items: MenuItem[]]}>()
const panel = useSidePanel()
</script>

<template>
  <header class="topbar">
    <button type="button" class="icon-button brand" id="panel-button" aria-label="Sessions and activity"
      title="Sessions and activity" aria-controls="side-panel" :aria-expanded="panel.visible.value"
      @click="panel.show(!panel.visible.value)"><Icon name="bridge" /></button>
    <SessionTabs @context-menu="(event, items) => emit('context-menu', event, items)" />
    <NotificationBell />
  </header>
</template>
