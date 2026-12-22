<script setup lang="ts">
import {computed, nextTick, ref, useTemplateRef} from "vue"
import type {ProviderRow, WorkflowChange, WorkflowTask} from "../../api/types"
import SelectMenu from "../../ui/SelectMenu.vue"
import {modelChoices, providerChoices} from "../../lib/choices"
import {effortChoices, sessionChoice} from "./choices"

type AddChange = Extract<WorkflowChange, {action: "add"}>

const props = defineProps<{
  tasks: readonly WorkflowTask[]
  providers: readonly ProviderRow[]
  sessionProvider: string
  busy: boolean
}>()
const emit = defineEmits<{add: [change: AddChange]}>()

const page = ref(1)
const title = ref("")
const prompt = ref("")
const files = ref("")
const provider = ref("")
const model = ref("")
const effort = ref("")
const dependencies = ref<string[]>([])

// Page 2 opens only when page 1 is complete; Back is always open.
const pageDone = computed(() => [title, prompt, files].every((field) => field.value.trim()))
const providerOptions = computed(() => [sessionChoice(props.providers, props.sessionProvider), ...providerChoices(props.providers, provider.value)])
const modelOptions = computed(() => modelChoices(props.providers, provider.value || props.sessionProvider, model.value || undefined))
const chosenModel = computed(() => model.value || modelOptions.value.find(({value}) => value === "sonnet")?.value || modelOptions.value[0]?.value || "")
const efforts = effortChoices()
const choices = useTemplateRef<HTMLElement>("choices")

async function next() {
  page.value = 2
  await nextTick()
  choices.value?.querySelector<HTMLElement>(".dropdown-button")?.focus()
}

function chooseProvider(value: string) {
  provider.value = value
  model.value = ""
}

function submit() {
  if (page.value === 1) {
    if (pageDone.value) void next()
    return
  }
  emit("add", {
    action: "add", title: title.value, prompt: prompt.value, model: chosenModel.value,
    provider: provider.value, effort: effort.value,
    files: files.value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean),
    depends_on: dependencies.value,
  })
}
</script>

<template>
  <form data-add @submit.prevent="submit">
    <div v-show="page === 1" data-page="1">
      <label>Title<input v-model="title" name="title" required maxlength="120" placeholder="Short name, e.g. Add retry to upload" autofocus></label>
      <label>Implementation prompt<textarea v-model="prompt" name="prompt" required rows="4" maxlength="20000" placeholder="What to build, how to check it, what not to touch. Plain text."></textarea></label>
      <label>Owned files (one relative path per line)<textarea v-model="files" name="files" required rows="2" :placeholder="'src/upload.py\ntests/test_upload.py'"></textarea></label>
    </div>
    <div v-show="page === 2" data-page="2">
      <div ref="choices" class="workflow-choices">
        <div class="field">Provider<SelectMenu label="Provider" :options="providerOptions" :value="provider" @update:value="chooseProvider" /></div>
        <div class="field">Model<SelectMenu label="Model" :options="modelOptions" :value="chosenModel" @update:value="model = $event" /></div>
        <div class="field">Effort<SelectMenu label="Effort" :options="efforts" :value="effort" @update:value="effort = $event" /></div>
      </div>
      <fieldset>
        <legend>Prerequisites</legend>
        <div data-dependencies>
          <label v-for="task in tasks" :key="task.id"><input v-model="dependencies" type="checkbox" name="dependency" :value="task.id">{{ task.title }}</label>
        </div>
      </fieldset>
    </div>
    <div class="dialog-actions">
      <button v-show="page === 2" type="button" class="secondary" data-back @click="page = 1">Back</button>
      <span class="small muted" data-step aria-live="polite">Page {{ page }} of 2</span>
      <button v-show="page === 1" type="button" class="primary" :disabled="!pageDone" data-next @click="next">Next</button>
      <button v-show="page === 2" type="submit" class="primary" :disabled="busy">Add task</button>
    </div>
  </form>
</template>
