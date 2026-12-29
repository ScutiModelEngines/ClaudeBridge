<script setup lang="ts">
import type {WaitingItem} from "../api/types"
import Icon from "../ui/Icon.vue"
import {press, pressOnly} from "../ui/usePress"
import {runAction} from "./actions"
import {useActiveSession} from "./useActiveSession"

const emit = defineEmits<{edit: [id: string, text: string]}>()
const {store, session} = useActiveSession()

function remove(event: MouseEvent, item: WaitingItem) {
  pressOnly(event.currentTarget as HTMLElement)
  return runAction(store, "unqueue " + item.id, () => store.actions.unqueue(item.id))
}
// Claude may have read the message meanwhile: the text comes back only once it is taken back.
async function edit(event: MouseEvent, item: WaitingItem) {
  const id = store.state.activeId
  if (await remove(event, item) && id !== null) emit("edit", id, item.text)
}
function steer(event: MouseEvent, item: WaitingItem) {
  pressOnly(event.currentTarget as HTMLElement)
  void runAction(store, "steer", () => store.actions.steer(item.id))
}
function steerNow(event: MouseEvent, item: WaitingItem) {
  void press(event.currentTarget as HTMLElement, () => store.actions.steer(item.id), {lazy: true, tip: "Steering"})
}
</script>

<template>
  <ul class="waiting-list" id="waiting-list" aria-label="Messages waiting to be sent" :hidden="!session?.waiting.length">
    <li v-for="item in session?.waiting ?? []" :key="item.id">
      <span class="small muted">{{ item.mode === "queue" ? "Queued" : "Sending" }}</span>
      <span class="waiting-text" :title="item.text">{{ item.text }}</span>
      <button type="button" class="icon-button msg-action" title="Edit message" aria-label="Edit message"
        @click="edit($event, item)"><Icon name="edit" /></button>
      <button type="button" class="icon-button msg-action" title="Remove message" aria-label="Remove message"
        @click="remove($event, item)"><Icon name="close" /></button>
      <button v-if="item.mode === 'steer'" type="button" class="icon-button msg-action" title="Steer now: stop the current step and read this"
        aria-label="Steer now: stop the current step and read this" @click="steerNow($event, item)"><Icon name="steer" /></button>
      <button v-else-if="!item.text.startsWith('/')" type="button" class="icon-button msg-action" title="Steer into current turn"
        aria-label="Steer into current turn" @click="steer($event, item)"><Icon name="steer" /></button>
    </li>
  </ul>
</template>
