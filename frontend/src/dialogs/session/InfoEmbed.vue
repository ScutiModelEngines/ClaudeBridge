<script setup lang="ts">
import CopyButton from "../../ui/CopyButton.vue"

const props = defineProps<{text: string}>()
</script>

<template>
  <div class="info-embed">
    <pre tabindex="0">{{ text }}</pre>
    <CopyButton :get-text="() => props.text" />
  </div>
</template>
