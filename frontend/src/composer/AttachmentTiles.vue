<script setup lang="ts">
import type {Attachment} from "../api/types"
import {useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"

defineProps<{files: Attachment[]}>()
const emit = defineEmits<{remove: [index: number]}>()
const dialogs = useDialogs()
</script>

<template>
  <ul class="tiles" id="tiles" aria-label="Attachments" :hidden="!files.length">
    <li v-for="(file, index) in files" :key="index" class="tile" :class="{picture: file.data}">
      <button type="button" class="tile-preview" :title="'Preview ' + file.name" :aria-label="'Preview ' + file.name"
        @click="dialogs.open('attachment-preview', file)">
        <img v-if="file.data" :src="`data:${file.type ?? 'text/plain'};base64,${file.data}`" :alt="file.name">
        <template v-else><Icon name="file" extra="muted" /><span class="tile-name">{{ file.name }}</span></template>
      </button>
      <button type="button" class="icon-button tile-remove" :aria-label="'Remove ' + file.name" :title="'Remove ' + file.name"
        @click="emit('remove', index)"><Icon name="close" /></button>
    </li>
  </ul>
</template>
