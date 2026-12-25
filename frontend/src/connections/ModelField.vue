<script setup lang="ts">
import {useId} from "vue"
import ModelMenu from "./ModelMenu.vue"
import type {ModelOption} from "./useTiers"

defineProps<{label: string; options: ModelOption[]; hint?: string}>()
const value = defineModel<string>({required: true})
const id = useId()
</script>

<template>
  <div class="connections-field">
    <div class="connections-label-row"><span class="connections-label">{{ label }}</span><slot /></div>
    <ModelMenu v-model="value" :label="label" :options="options" :describedby="hint ? id : undefined" />
    <span v-if="hint" :id="id" class="connections-hint small muted">{{ hint }}</span>
  </div>
</template>
