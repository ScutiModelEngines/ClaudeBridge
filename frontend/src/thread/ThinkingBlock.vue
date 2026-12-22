<script setup lang="ts">
import {computed, inject} from "vue"
import {ThreadKey, type ThinkingNode} from "./types"

const props = defineProps<{node: ThinkingNode}>()
const thread = inject(ThreadKey)!
const open = computed(() => thread.ui.thinking.has(props.node.key))

function toggle() {
  if (!thread.ui.thinking.delete(props.node.key)) thread.ui.thinking.add(props.node.key)
}
</script>

<template>
  <details class="thinking-block" :open="open">
    <summary @click.prevent="toggle">Thinking</summary>
    <p>{{ node.text }}</p>
  </details>
</template>
