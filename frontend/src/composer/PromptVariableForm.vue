<script setup lang="ts">
import {computed, onMounted, ref, useTemplateRef} from "vue"
import {fillTemplate} from "./prompt-library"

const props = defineProps<{body: string; variables: readonly string[]}>()
const emit = defineEmits<{submit: [text: string]; cancel: []}>()

const values = ref<Record<string, string>>(Object.fromEntries(props.variables.map((variable) => [variable, ""])))
const preview = computed(() => fillTemplate(props.body, values.value))
const form = useTemplateRef<HTMLFormElement>("form")

onMounted(() => form.value?.querySelector<HTMLInputElement>("input")?.focus())

function submit() {
  emit("submit", preview.value)
}
</script>

<template>
  <form ref="form" class="prompt-vars" @submit.prevent="submit">
    <p class="small muted">Fill in each variable once. Values are inserted as you type them.</p>
    <label v-for="variable in variables" :key="variable">{{ variable }}
      <input v-model="values[variable]" :name="variable" :placeholder="`Value for {{${variable}}}`"
        autocapitalize="off" autocomplete="off" spellcheck="false">
    </label>
    <div class="dialog-actions">
      <button type="button" @click="emit('cancel')">Cancel</button>
      <button type="submit" class="primary">Insert</button>
    </div>
  </form>
</template>
