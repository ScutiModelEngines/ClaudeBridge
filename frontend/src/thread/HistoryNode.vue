<script setup lang="ts">
import {computed, inject} from "vue"
import ActivityBlock from "./ActivityBlock.vue"
import MediaCard from "./MediaCard.vue"
import MessageItem from "./MessageItem.vue"
import ThinkingBlock from "./ThinkingBlock.vue"
import ToolCard from "./ToolCard.vue"
import {ThreadKey, type HistoryItem} from "./types"

defineOptions({name: "HistoryNode"})
const props = defineProps<{node: HistoryItem}>()
const thread = inject(ThreadKey)!

const open = computed(() => props.node.kind === "fold"
  && (thread.ui.folds.get(props.node.key) ?? props.node.running))

function toggle() {
  thread.ui.folds.set(props.node.key, !open.value)
}
</script>

<template>
  <div v-if="node.kind === 'date'" class="thread-date"><time>{{ node.text }}</time></div>
  <MessageItem v-else-if="node.kind === 'message'" :node="node" />
  <MediaCard v-else-if="node.kind === 'media'" :file="node.file" />
  <ToolCard v-else-if="node.kind === 'card'" :node="node" />
  <ActivityBlock v-else-if="node.kind === 'activity'" :node="node" />
  <ThinkingBlock v-else-if="node.kind === 'thinking'" :node="node" />
  <details v-else class="activity-group" :class="{process: node.process}" :open="open">
    <summary @click.prevent="toggle">{{ node.label }}</summary>
    <div class="activity" :aria-label="node.process ? undefined : 'Tool calls and file changes'">
      <HistoryNode v-for="child in node.children" :key="child.kind + child.key" :node="child" />
    </div>
  </details>
</template>
