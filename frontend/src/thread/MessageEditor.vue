<script setup lang="ts">
import {computed, inject, onMounted, ref} from "vue"
import {onFormatInput, onFormatKey, onFormatPaste} from "../composer/textFormatting"
import {StoreKey, type SessionMessage} from "../store/types"
import {hasTable} from "../lib/prompt-table"
import {filesOf} from "./message-text"
import {ThreadKey} from "./types"

const props = defineProps<{message: SessionMessage}>()
const store = inject(StoreKey)!
const thread = inject(ThreadKey)!

const input = ref<HTMLTextAreaElement>()
const text = computed({
  get: () => thread.ui.editing?.text ?? "",
  set: (value) => { if (thread.ui.editing) thread.ui.editing.text = value }
})
const blocked = computed(() => !text.value.trim() || !thread.rework)

onMounted(() => {
  input.value?.focus({preventScroll: true})
  input.value?.setSelectionRange(text.value.length, text.value.length)
})

function close() {
  thread.ui.editing = null
}

async function submit() {
  const messageId = props.message.message_id
  if (blocked.value || !messageId) return
  const value = text.value.trim()
  const files = filesOf(props.message)
  const ok = await thread.run("edit", async () => {
    if (!await store.actions.edit(messageId, value, files)) {
      throw new Error("Stop the current response before editing a message.")
    }
  })
  if (ok) close()
}

function keydown(event: KeyboardEvent) {
  onFormatKey(event)
  if (event.isComposing || event.keyCode === 229) return
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault()
    submit()
  } else if (event.key === "Escape") {
    event.preventDefault()
    close()
  }
}
</script>

<template>
  <form class="message-edit" @submit.prevent="submit">
    <textarea ref="input" v-model="text" rows="2" aria-label="Edit message"
      :data-table="hasTable(text) || undefined" @keydown="keydown" @beforeinput="onFormatInput($event as InputEvent)" @paste="onFormatPaste"></textarea>
    <div class="message-edit-actions row">
      <button type="button" class="secondary" @click="close">Cancel</button>
      <button type="submit" class="primary" :disabled="blocked">Resend</button>
    </div>
  </form>
</template>
