<script setup lang="ts">
import CopyButton from "../../ui/CopyButton.vue"

// A read-only text block with a copy icon button in its upper right corner.
const props = defineProps<{text: string}>()
</script>

<template>
  <div class="info-embed">
    <pre tabindex="0">{{ text }}</pre>
    <CopyButton :get-text="() => props.text" />
  </div>
</template>
