<script setup lang="ts">
import {computed, inject} from "vue"
import {clock} from "../lib/format"
import {StoreKey} from "../store/types"
import ActivityBlock from "./ActivityBlock.vue"
import AttachmentTile from "./AttachmentTile.vue"
import MarkdownBlock from "./MarkdownBlock.vue"
import MessageActions from "./MessageActions.vue"
import MessageEditor from "./MessageEditor.vue"
import ThinkingBlock from "./ThinkingBlock.vue"
import {turnSummary} from "./turn-summary"
import {ThreadKey, type MessageNode} from "./types"

const props = defineProps<{node: MessageNode}>()
const store = inject(StoreKey)!
const thread = inject(ThreadKey)!

const sent = computed(() => {
  const {message} = props.node
  if (typeof message.display_time === "string") return message.display_time
  return message.sent_at == null ? "" : clock(message.sent_at)
})
const attachments = computed(() => (props.node.message.blocks ?? []).filter((block) => block?.type === "attachment"))
const caretInText = computed(() => props.node.caret && !attachments.value.length
  && props.node.parts[props.node.parts.length - 1]?.kind === "text")
const summary = computed(() => props.node.message.done && !props.node.caret
  ? turnSummary(props.node.message.done, store.state.providers) : "")
</script>

<template>
  <article class="message" :class="[node.user ? 'user' : 'assistant', {continued: !node.named}]">
    <div v-if="node.named" class="message-heading">{{ node.user ? "You" : "ClaudeBridge" }}<time v-if="sent" class="small muted">{{ sent }}</time></div>
    <template v-for="(part, index) in node.parts" :key="part.key">
      <ThinkingBlock v-if="part.kind === 'thinking'" :node="part" />
      <ActivityBlock v-else-if="part.kind === 'activity'" :node="part" />
      <MarkdownBlock v-else :text="part.text" :session-id="thread.sessionId"
        :caret="caretInText && index === node.parts.length - 1" />
    </template>
    <MessageEditor v-if="node.editing" :message="node.message" />
    <div v-if="attachments.length" class="message-attachments row wrap">
      <AttachmentTile v-for="(block, index) in attachments" :key="index" :block="block" />
    </div>
    <p v-if="summary" class="turn-done small muted">{{ summary }}</p>
    <MessageActions v-if="node.turn" :message="node.message" :turn="node.turn" :user="node.user" />
    <span v-if="node.caret && !caretInText" class="caret" aria-hidden="true"></span>
  </article>
</template>
