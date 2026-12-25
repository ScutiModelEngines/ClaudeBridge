<script setup lang="ts">
import {useId} from "vue"

defineProps<{models: readonly string[]}>()
const value = defineModel<string>({required: true})
const id = useId()
</script>

<template>
  <div class="connections-field">
    <label class="connections-label" :for="id">Default model</label>
    <input :id="id" v-model="value" type="text" name="model" :list="`${id}-models`" autocomplete="off" spellcheck="false"
      :aria-describedby="`${id}-hint`">
    <span :id="`${id}-hint`" class="connections-hint small muted">New sessions start on this model ID. Leave blank to start on Standard.</span>
    <datalist :id="`${id}-models`"><option v-for="model in models" :key="model" :value="model" /></datalist>
  </div>
</template>
