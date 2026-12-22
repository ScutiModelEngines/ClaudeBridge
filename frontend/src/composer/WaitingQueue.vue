<script setup lang="ts">
import type {WaitingItem} from "../api/types"
import Icon from "../ui/Icon.vue"
import {pressOnly} from "../ui/usePress"
import {runAction} from "./actions"
import {useActiveSession} from "./useActiveSession"

const emit = defineEmits<{edit: [text: string]}>()
const {store, session} = useActiveSession()

function remove(event: MouseEvent, item: WaitingItem) {
  pressOnly(event.currentTarget as HTMLElement)
  void runAction(store, "unqueue", () => store.actions.unqueue(item.id))
}
function edit(event: MouseEvent, item: WaitingItem) {
  emit("edit", item.text)
  remove(event, item)
}
function steer(event: MouseEvent, item: WaitingItem) {
  pressOnly(event.currentTarget as HTMLElement)
  void runAction(store, "steer", () => store.actions.steer(item.id))
}
</script>

<template>
  <ul class="waiting-list" id="waiting-list" aria-label="Messages waiting to be sent" :hidden="!session?.waiting.length">
    <li v-for="item in session?.waiting ?? []" :key="item.id">
      <span class="small muted">{{ item.mode === "queue" ? "Queued" : "Sending" }}</span>
      <span class="waiting-text" :title="item.text">{{ item.text }}</span>
      <!-- What is already inside the turn cannot be taken back. -->
      <template v-if="item.mode === 'queue'">
        <button type="button" class="icon-button msg-action" title="Edit queued message" aria-label="Edit queued message"
          @click="edit($event, item)"><Icon name="edit" /></button>
        <button type="button" class="icon-button msg-action" title="Remove from queue" aria-label="Remove from queue"
          @click="remove($event, item)"><Icon name="close" /></button>
        <button v-if="!item.text.startsWith('/')" type="button" class="icon-button msg-action" title="Steer into current turn"
          aria-label="Steer into current turn" @click="steer($event, item)"><Icon name="steer" /></button>
      </template>
    </li>
  </ul>
</template>
