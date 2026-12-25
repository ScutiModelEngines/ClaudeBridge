<script setup lang="ts">
import {computed, inject, onMounted, ref, watch} from "vue"
import PromptEditor from "../composer/PromptEditor.vue"
import {toMarkdown, toPromptText} from "../lib/prompt-fences"
import {StoreKey, type SessionMessage} from "../store/types"
import {filesOf} from "./message-text"
import {ThreadKey} from "./types"

const props = defineProps<{message: SessionMessage}>()
const store = inject(StoreKey)!
const thread = inject(ThreadKey)!

const editor = ref<InstanceType<typeof PromptEditor>>()
const text = ref(toPromptText(thread.ui.editing?.text ?? ""))
watch(text, (value) => { if (thread.ui.editing) thread.ui.editing.text = toMarkdown(value) })
const blocked = computed(() => !text.value.trim() || !thread.rework)

onMounted(() => editor.value?.toEnd())

function close() {
  thread.ui.editing = null
}

async function submit() {
  const messageId = props.message.message_id
  if (blocked.value || !messageId) return
  const value = toMarkdown(text.value).trim()
  const files = filesOf(props.message)
  const ok = await thread.run("edit", async () => {
    if (!await store.actions.edit(messageId, value, files)) {
      throw new Error("Stop the current response before editing a message.")
    }
  })
  if (ok) close()
}

function keydown(event: KeyboardEvent) {
  if (event.defaultPrevented || !(event.target as HTMLElement).matches("textarea, prompt-field") || event.isComposing || event.keyCode === 229) return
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
  <form class="message-edit" @keydown="keydown" @submit.prevent="submit">
    <PromptEditor ref="editor" v-model="text" :disabled="false" label="Edit message" />
    <div class="message-edit-actions row">
      <button type="button" class="secondary" @click="close">Cancel</button>
      <button type="submit" class="primary" :disabled="blocked">Resend</button>
    </div>
  </form>
</template>
