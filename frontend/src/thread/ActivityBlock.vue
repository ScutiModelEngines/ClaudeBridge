<script setup lang="ts">
import ToolCard from "./ToolCard.vue"
import type {ActivityNode} from "./types"

defineProps<{node: ActivityNode}>()
</script>

<template>
  <div class="activity" aria-label="Tool calls and file changes"><ToolCard v-for="card in node.cards" :key="card.key" :node="card" /></div>
</template>
