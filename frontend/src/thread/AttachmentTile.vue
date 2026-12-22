<script setup lang="ts">
import {computed} from "vue"
import type {MessageBlock} from "../api/types"
import {useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import {fileOf} from "./message-text"

const props = defineProps<{block: MessageBlock}>()
const dialogs = useDialogs()
const file = computed(() => fileOf(props.block))
const source = computed(() => file.value.data
  ? "data:" + (file.value.type ?? "text/plain") + ";base64," + file.value.data : "")
</script>

<template>
  <div class="tile no-remove" :class="{picture: file.data}">
    <button type="button" class="tile-preview" :title="'Preview ' + file.name" :aria-label="'Preview ' + file.name"
      @click="dialogs.open('attachment-preview', file)">
      <img v-if="file.data" :src="source" :alt="file.name">
      <template v-else><Icon name="file" extra="muted" /><span class="tile-name">{{ file.name }}</span></template>
    </button>
  </div>
</template>
