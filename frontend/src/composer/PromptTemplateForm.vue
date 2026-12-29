<script setup lang="ts">
import {computed, onMounted, ref, useTemplateRef} from "vue"
import {toast} from "../ui/toasts"
import type {PromptTemplate} from "./prompt-library"
import {validateTemplate, variablesOf} from "./prompt-library"

const props = defineProps<{templates: readonly PromptTemplate[]; entry?: PromptTemplate}>()
const emit = defineEmits<{save: [name: string, body: string]; cancel: []}>()

const name = ref(props.entry?.name ?? "")
const body = ref(props.entry?.body ?? "")
const variables = computed(() => variablesOf(body.value))
const nameInput = useTemplateRef<HTMLInputElement>("nameInput")

onMounted(() => nameInput.value?.focus())

function submit() {
  const failure = validateTemplate(props.templates, name.value, body.value, props.entry?.id)
  if (failure) return toast("error", failure)
  emit("save", name.value, body.value)
}
</script>

<template>
  <form class="prompt-form" @submit.prevent="submit">
    <label>Name
      <input ref="nameInput" v-model="name" name="name" maxlength="80" placeholder="For example Review changes" autocomplete="off">
    </label>
    <label>Markdown
      <textarea v-model="body" name="body" rows="8" class="prompt-body" placeholder="Review the diff of {{branch}} in {{folder}}." spellcheck="false"></textarea>
    </label>
    <p class="small muted prompt-vars-note" :hidden="!variables.length">Variables: <code v-for="variable in variables" :key="variable" class="prompt-var" v-text="'{{' + variable + '}}'"></code></p>
    <div class="dialog-actions">
      <button type="button" @click="emit('cancel')">Cancel</button>
      <button type="submit" class="primary">{{ entry ? "Save" : "Create" }}</button>
    </div>
  </form>
</template>
