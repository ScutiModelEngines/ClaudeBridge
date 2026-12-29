<script setup lang="ts">
import {computed} from "vue"
import Icon from "../ui/Icon.vue"
import type {PromptTemplate} from "./prompt-library"
import {variablesOf} from "./prompt-library"

const props = defineProps<{entry: PromptTemplate}>()
const emit = defineEmits<{insert: []; edit: []; remove: []}>()

const preview = computed(() => props.entry.body.replace(/\s+/g, " ").trim().slice(0, 140))
const variables = computed(() => variablesOf(props.entry.body))
</script>

<template>
  <li class="prompt-row">
    <button type="button" class="folder-row prompt-row-main" :title="`Insert ${entry.name}`" @click="emit('insert')">
      <Icon name="file" />
      <span class="prompt-row-text">
        <span class="prompt-row-name">{{ entry.name }}</span>
        <span class="small muted prompt-row-preview">{{ preview }}</span>
      </span>
      <span v-if="variables.length" class="small muted prompt-row-vars" :title="'Variables: ' + variables.join(', ')">{{ variables.length }} variable{{ variables.length === 1 ? "" : "s" }}</span>
    </button>
    <button type="button" class="icon-button" :aria-label="`Edit ${entry.name}`" title="Edit" @click="emit('edit')"><Icon name="edit" /></button>
    <button type="button" class="icon-button error" :aria-label="`Delete ${entry.name}`" title="Delete" @click="emit('remove')"><Icon name="trash" /></button>
  </li>
</template>
