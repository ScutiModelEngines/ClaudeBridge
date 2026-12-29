<script setup lang="ts">
import {computed, inject, ref} from "vue"
import {clock} from "../lib/format"
import {StoreKey, type SessionMessage} from "../store/types"
import {copyText} from "../ui/clipboard"
import {askConfirm} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import {press, pressOnly} from "../ui/usePress"
import {filesOf, textOf} from "./message-text"
import {isPinned, needsUnpinConfirm, pinsFor, togglePinned, unpin} from "./pin-notes"
import {ThreadKey} from "./types"

const props = defineProps<{message: SessionMessage; turn: SessionMessage[]; user: boolean}>()
const store = inject(StoreKey)!
const thread = inject(ThreadKey)!

const text = () => props.user ? textOf(props.message) : props.turn.map(textOf).filter(Boolean).join("\n\n")

function ago(): string {
  const done = props.message.done?.finished_at
  const seconds = props.message.sent_at ?? (typeof done === "number" ? done : undefined)
  if (seconds == null) return ""
  const gap = Date.now() / 1000 - seconds
  return gap < 60 ? "Just now" : gap < 3600 ? Math.floor(gap / 60) + " min ago" : clock(seconds)
}

const button = (event: Event) => event.currentTarget as HTMLButtonElement

function copy(event: Event) {
  const value = text()
  press(button(event), () => copyText(value), {tip: "Copied", failTip: "Copy failed"})
}

// Fork copies the whole conversation: Claude Code cannot fork at one message.
function fork(event: Event) {
  press(button(event), async () => {
    const meta = thread.session?.meta
    if (!meta?.claude_session_id) throw new Error("Send a message first")
    await store.actions.createSession({resume: meta.claude_session_id, fork: true, cwd: meta.cwd,
      provider: meta.provider, model: meta.model, effort: meta.effort, permission_mode: meta.permission_mode,
      parent_id: thread.sessionId ?? undefined})
  }, {lazy: true, tip: "Forked"})
}

async function retry(event: Event) {
  pressOnly(button(event))
  const id = thread.sessionId
  const messageId = props.message.message_id
  if (!thread.rework || id === null || !messageId) return
  const composer = thread.composer
  // Put the text in the box at once; the server rewind runs behind it.
  const before = composer?.read(id)
  const value = text()
  const files = filesOf(props.message)
  composer?.fill(id, {text: value, files})
  composer?.focus()
  let rewound: {text: string} | null | undefined
  const ok = await thread.run("retry", async () => {
    rewound = await store.actions.retry(messageId)
    if (!rewound) throw new Error("Stop the current response before you retry a message.")
  })
  if (thread.sessionId !== id || !composer) return
  if (!ok || !rewound) {
    // The server may have rewound before the answer failed: then the request is gone, so keep its text in the box.
    const stillShown = thread.session?.messages.some((item) => item.message_id === messageId)
    if (stillShown && before && composer.read(id).text === value) composer.fill(id, before)
    return
  }
  if (rewound.text !== undefined && rewound.text !== value && composer.read(id).text === value) {
    composer.fill(id, {text: rewound.text, files})
  }
}

function edit(event: Event) {
  pressOnly(button(event))
  if (thread.rework && props.message.message_id) {
    thread.ui.editing = {messageId: props.message.message_id, text: text()}
  }
}

const pinned = computed(() => isPinned(thread.sessionId, props.message.message_id))
async function pin(event: Event) {
  pressOnly(button(event))
  const id = props.message.message_id
  const sessionId = thread.sessionId
  if (!id || !sessionId) return
  const pins = pinsFor(sessionId)
  if (needsUnpinConfirm(pins, id)) {
    const ok = await askConfirm({title: "Unpin this reply?", text: "Its note will be removed with the pin.", label: "Unpin", run: () => {}})
    if (!ok) return
    unpin(sessionId, id)
    return
  }
  togglePinned(sessionId, id)
}

const speaking = ref(false)
function speak() {
  if (!("speechSynthesis" in window)) return
  if (speechSynthesis.speaking) { speechSynthesis.cancel(); return }
  const utterance = new SpeechSynthesisUtterance(text().replace(/[`*#>_]/g, ""))
  utterance.onstart = () => { speaking.value = true }
  utterance.onend = utterance.onerror = () => { speaking.value = false }
  speechSynthesis.speak(utterance)
}

const steered = computed(() => !!props.message.steered)
</script>

<template>
  <div class="msg-actions row">
    <template v-if="user && !steered">
      <button type="button" class="icon-button msg-action" title="Retry from here" aria-label="Retry from here"
        :disabled="!thread.rework" @click="retry"><Icon name="retry" /></button>
      <button type="button" class="icon-button msg-action" title="Edit message" aria-label="Edit message"
        :disabled="!thread.rework" @click="edit"><Icon name="edit" /></button>
    </template>
    <button type="button" class="icon-button msg-action" title="Copy" aria-label="Copy" @click="copy"><Icon name="copy" /></button>
    <button type="button" class="icon-button msg-action" title="Fork conversation" aria-label="Fork conversation"
      @click="fork"><Icon name="fork" /></button>
    <template v-if="!user">
      <button type="button" class="icon-button msg-action" :title="pinned ? 'Unpin' : 'Pin'" :aria-label="pinned ? 'Unpin' : 'Pin'"
        :aria-pressed="pinned" @click="pin"><Icon name="pin" /></button>
      <button type="button" class="icon-button msg-action" title="Read aloud" aria-label="Read aloud"
        :aria-pressed="speaking" @click="speak"><Icon name="speaker" /></button>
      <span class="small muted msg-time">{{ ago() }}</span>
    </template>
  </div>
</template>
