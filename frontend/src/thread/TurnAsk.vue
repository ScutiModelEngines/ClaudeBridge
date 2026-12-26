<script setup lang="ts">
import {computed, inject, onMounted, onUnmounted, ref} from "vue"
import {clock} from "../lib/format"
import Icon from "../ui/Icon.vue"
import {narrow} from "../ui/narrow"
import AttachmentTile from "./AttachmentTile.vue"
import MarkdownBlock from "./MarkdownBlock.vue"
import MessageActions from "./MessageActions.vue"
import MessageEditor from "./MessageEditor.vue"
import {ThreadKey, type MessageNode} from "./types"

const props = defineProps<{node: MessageNode}>()
const emit = defineEmits<{pinned: [height: number]}>()
const thread = inject(ThreadKey)!

const sent = computed(() => {
  const {message} = props.node
  if (typeof message.display_time === "string") return message.display_time
  return message.sent_at == null ? "" : clock(message.sent_at)
})
const attachments = computed(() => (props.node.message.blocks ?? []).filter((block) => block?.type === "attachment"))
const texts = computed(() => props.node.parts.filter((part) => part.kind === "text"))

// A long question is cut to a few lines, so the pinned heading never covers its own answer.
const head = ref<HTMLElement>()
const copy = ref<HTMLElement>()
const open = ref(false)
const long = ref(false)
// Phones keep the time and the buttons of a request behind its arrow.
const moreLabel = computed(() => open.value ? "Show less" : narrow.value ? "Show message options" : "Show the whole message")
let observer: ResizeObserver | undefined
onMounted(() => {
  observer = new ResizeObserver(() => {
    if (copy.value && !open.value) long.value = copy.value.scrollHeight > copy.value.clientHeight + 1
    emit("pinned", open.value || props.node.editing ? 0 : head.value?.offsetHeight ?? 0)
  })
  observer.observe(copy.value!)
  observer.observe(head.value!)
})
onUnmounted(() => observer?.disconnect())
</script>

<template>
  <article class="message user">
    <div ref="head" class="turn-ask" :data-open="open || node.editing ? '' : undefined">
      <div class="message-heading">You</div>
      <div v-show="!node.editing" class="turn-ask-bubble">
        <div ref="copy" class="turn-ask-text" :data-clamped="long && !open ? '' : undefined">
          <MarkdownBlock v-for="part in texts" :key="part.key" :text="part.text" :session-id="thread.sessionId" />
          <p v-if="!texts.length" class="muted">{{ attachments.length === 1 ? "Attached a file" : `Attached ${attachments.length} files` }}</p>
        </div>
      </div>
      <MessageEditor v-if="node.editing" :message="node.message" />
      <div v-else class="turn-ask-end row">
        <MessageActions v-if="node.turn && thread.wide" :message="node.message" :turn="node.turn" user />
        <button v-if="long || (narrow && node.turn)" type="button" class="icon-button turn-ask-more" :aria-expanded="open"
          :title="moreLabel" :aria-label="moreLabel"
          @click="open = !open"><Icon name="down" /></button>
        <time v-if="sent && (!narrow || open)" class="small muted">{{ sent }}</time>
      </div>
    </div>
    <div v-if="attachments.length" class="message-attachments row wrap">
      <AttachmentTile v-for="(block, index) in attachments" :key="index" :block="block" />
    </div>
    <MessageActions v-if="node.turn && !thread.wide && !node.editing && (!narrow || open)" :message="node.message" :turn="node.turn" user />
  </article>
</template>
