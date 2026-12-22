<script setup lang="ts">
import type {FileDiff} from "../lib/diff"

defineProps<{diff: FileDiff}>()
</script>

<template>
  <div class="diff-scroll" tabindex="0" role="region" :aria-label="'Unified diff for ' + diff.path">
    <div v-for="([before, after, line, kind], index) in diff.rows" :key="index" class="diff-row" :class="kind">
      <span>{{ before }}</span><span>{{ after }}</span><code>{{ line }}</code>
    </div>
  </div>
</template>
