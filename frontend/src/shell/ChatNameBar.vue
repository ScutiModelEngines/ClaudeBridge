<script setup lang="ts">
import {computed, inject, nextTick, ref, watch} from "vue"
import {StoreKey, TransportKey, type Store} from "../store/types"
import type {Transport} from "../api/types"
import Icon from "../ui/Icon.vue"
import {renameRequest} from "./attention"

const TITLE_LIMIT = 100
const store = inject(StoreKey) as Store
const api = inject(TransportKey) as Transport
const input = ref<HTMLInputElement>()
const renameButton = ref<HTMLButtonElement>()
const renaming = ref(false)
const saving = ref(false)
const draft = ref("")
const session = computed(() => store.state.activeId === null ? undefined : store.state.byId[store.state.activeId])
const name = computed(() => {
  if (!session.value) return ""
  const row = store.state.sessions.find(({id}) => id === store.state.activeId)
  return session.value.meta.title || row?.title || "New session"
})

async function startRename() {
  if (!session.value || saving.value) return
  if (!renaming.value) {
    draft.value = session.value.meta.title || ""
    renaming.value = true
  }
  await nextTick()
  input.value?.focus()
  input.value?.select()
}

async function commitRename() {
  if (!renaming.value) return
  const id = store.state.activeId
  const target = session.value
  const raw = draft.value.trim()
  const title = raw.slice(0, TITLE_LIMIT)
  if (id === null || !target || !title || raw === (target.meta.title || "")) {
    renaming.value = false
    return
  }
  saving.value = true
  try {
    const updated = await api.patchSession(id, {title})
    store.dispatch({type: "ui:session", session: updated})
  } catch (failure) {
    target.notice = {type: "error", text: failure instanceof Error ? failure.message : String(failure)}
  }
  saving.value = false
  renaming.value = false
}

async function cancelRename() {
  renaming.value = false
  await nextTick()
  renameButton.value?.focus()
}

function onKeydown(event: KeyboardEvent) {
  if (event.isComposing) return
  if (event.key === "Enter") {
    event.preventDefault()
    commitRename()
  } else if (event.key === "Escape") {
    event.preventDefault()
    cancelRename()
  }
}

watch(() => store.state.activeId, () => { renaming.value = false })
watch(renameRequest, startRename)

defineExpose({startRename})
</script>

<template>
  <header class="chat-name-bar">
    <button v-show="!renaming" ref="renameButton" type="button" class="icon-button" id="chat-rename" aria-label="Rename chat"
      title="Rename chat" :disabled="!session || saving" @click="startRename"><Icon name="edit" /></button>
    <button v-show="renaming" type="button" class="icon-button" id="chat-save" aria-label="Save chat name"
      title="Save chat name" :disabled="saving" @click="commitRename"><Icon name="check" /></button>
    <h2 v-show="!renaming" class="chat-name" id="chat-name" :title="name">{{ name }}</h2>
    <input v-show="renaming" ref="input" v-model="draft" class="chat-name-input" id="chat-name-input" type="text"
      :maxlength="TITLE_LIMIT" aria-label="Chat name" autocomplete="off" spellcheck="false" :disabled="saving"
      @keydown="onKeydown">
    <slot />
  </header>
</template>
