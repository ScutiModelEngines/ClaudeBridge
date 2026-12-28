<script setup lang="ts">
import {ref} from "vue"
import type {Command as MenuItem} from "../dialogs/session/menu-item"
import Icon from "../ui/Icon.vue"
import ThemeButton from "../ui/ThemeButton.vue"
import BridgeMenu from "./BridgeMenu.vue"
import ChatList from "./ChatList.vue"
import {useSidePanel} from "./panel-state"
import ThisChat from "./ThisChat.vue"

defineProps<{loading?: boolean; error?: string; searchOpen?: boolean}>()
const emit = defineEmits<{
  "stop-bridge": []
  "restart-bridge": []
  "update-bridge": [progress: HTMLElement]
  "context-menu": [event: MouseEvent, items: MenuItem[]]
  "search-chat": []
}>()
const panel = useSidePanel()
const query = ref("")
const search = ref<HTMLInputElement>()
const list = ref<InstanceType<typeof ChatList>>()

function clearSelection() {
  list.value?.clear()
  search.value?.focus()
}
</script>

<template>
  <Teleport defer to="#environment-sheet" :disabled="!panel.narrow.value">
    <aside class="side-panel" id="side-panel" aria-label="Chats" :hidden="!panel.visible.value">
      <div class="side-top">
        <div class="side-search">
          <Icon name="search" />
          <input ref="search" v-model="query" type="search" id="session-search" placeholder="Search chats" aria-label="Search chats" autocomplete="off">
        </div>
        <button type="button" class="icon-button modal-close sheet-close" id="close-sheet" aria-label="Close side panel"
          @click="panel.show(false)"><Icon name="close" /></button>
      </div>
      <ChatList ref="list" :query="query" :loading="loading" :error="error" @search="search?.focus()"
        @context-menu="(event, items) => emit('context-menu', event, items)" />
      <ThisChat :search-open="searchOpen" @search-chat="emit('search-chat')" />
      <footer class="side-foot">
        <template v-if="list?.picked.size">
          <span class="picked-count" role="status">{{ list.picked.size }} selected</span>
          <button v-if="list.pickedOpen.length" type="button" class="secondary" title="Close selected chats" @click="list.closePicked()">Close {{ list.pickedOpen.length }}</button>
          <button v-if="list.deletes" type="button" class="icon-button error" aria-label="Delete selected chats" title="Delete selected chats" @click="list.removePicked()"><Icon name="trash" /></button>
          <button type="button" class="icon-button" aria-label="Clear selection" title="Clear selection" @click="clearSelection"><Icon name="close" /></button>
        </template>
        <template v-else>
          <BridgeMenu @stop="emit('stop-bridge')" @restart="emit('restart-bridge')" @update="emit('update-bridge', $event)" />
          <ThemeButton />
        </template>
      </footer>
    </aside>
  </Teleport>
</template>
