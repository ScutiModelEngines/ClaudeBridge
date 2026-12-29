<script setup lang="ts">
import {computed, inject, ref, watch} from "vue"
import {StoreKey} from "../store/types"
import {useDialogs, type ConfirmOptions} from "../ui/dialogs"
import AppDialog from "../ui/AppDialog.vue"
import Icon from "../ui/Icon.vue"
import {toast, toastError} from "../ui/toasts"
import PromptLibraryRow from "./PromptLibraryRow.vue"
import PromptTemplateForm from "./PromptTemplateForm.vue"
import PromptVariableForm from "./PromptVariableForm.vue"
import {libraryScope, variablesOf, type PromptTemplate} from "./prompt-library"
import {clearSelection, savedSelectionFor} from "./prompt-selection"
import {promptLibraryStore} from "./usePromptLibrary"

const emit = defineEmits<{insert: [text: string, selection: {start: number; end: number} | null]; closed: []}>()

const dialogs = useDialogs()
const store = inject(StoreKey)!
const open = computed(() => dialogs.state["prompt-library"]?.open === true)
const library = promptLibraryStore
const scope = libraryScope(window.location.hostname)
const query = ref("")
const view = ref<"list" | "edit" | "fill">("list")
const editing = ref<PromptTemplate | undefined>()
const filling = ref<PromptTemplate | undefined>()

const templates = computed(() => library.templates)
const shown = computed(() => {
  const needle = query.value.trim().toLowerCase()
  if (!needle) return templates.value
  return templates.value.filter(({name, body}) => name.toLowerCase().includes(needle) || body.toLowerCase().includes(needle))
})

watch(open, (value) => {
  if (value) {
    query.value = ""
    view.value = "list"
    editing.value = undefined
    filling.value = undefined
  }
})

function startNew() {
  editing.value = undefined
  view.value = "edit"
}
function startEdit(entry: PromptTemplate) {
  editing.value = entry
  view.value = "edit"
}
function save(name: string, body: string) {
  try {
    if (editing.value) library.update(editing.value.id, name, body)
    else library.create(name, body)
    view.value = "list"
    editing.value = undefined
  } catch (failure) {
    toastError(failure)
  }
}
async function remove(entry: PromptTemplate) {
  const options: ConfirmOptions = {title: `Delete “${entry.name}”?`, text: "The template leaves this library. Text already typed into a message stays.",
    label: "Delete", run: () => { library.remove(entry.id) }}
  if (await dialogs.askConfirm(options)) toast("warning", `Deleted “${entry.name}”.`)
}
function insert(text: string) {
  const selection = savedSelectionFor(store.state.activeId)
  clearSelection()
  emit("insert", text, selection)
  dialogs.close("prompt-library")
}
function choose(entry: PromptTemplate) {
  if (variablesOf(entry.body).length) {
    filling.value = entry
    view.value = "fill"
    return
  }
  insert(entry.body)
}
function retry() {
  if (library.retry()) toast("warning", "Saved to this browser.")
  else toastError(library.error)
}
function onDialogOpen(value: boolean) {
  if (value) return
  dialogs.close("prompt-library")
  emit("closed")
}
</script>

<template>
  <AppDialog id="prompt-library-dialog" size="medium" labelledby="prompt-library-heading" :open="open" @update:open="onDialogOpen">
    <div class="row spread">
      <h2 id="prompt-library-heading">{{ view === "edit" ? (editing ? "Edit template" : "New template") : view === "fill" ? "Fill in variables" : "Prompt library" }}</h2>
      <button type="button" class="icon-button modal-close" aria-label="Close" title="Close" @click="dialogs.close('prompt-library')"><Icon name="close" /></button>
    </div>

    <template v-if="view === 'list'">
      <p class="small muted prompt-library-scope" role="note">
        {{ scope === "device" ? "Saved in this browser on this computer only." : "Kept in memory for this tab only. Saving to the browser needs this computer's local address." }}
      </p>
      <div class="row prompt-library-search">
        <input v-model="query" type="search" aria-label="Filter templates" placeholder="Filter templates" autocomplete="off" spellcheck="false" autofocus>
        <button type="button" class="primary" @click="startNew"><Icon name="plus" />New template</button>
      </div>
      <ul class="prompt-library-list" aria-label="Prompt templates">
        <PromptLibraryRow v-for="entry in shown" :key="entry.id" :entry="entry" @insert="choose(entry)" @edit="startEdit(entry)" @remove="remove(entry)" />
        <li v-if="!templates.length" class="small muted folder-empty">No templates yet. Make one to insert it in any message.</li>
        <li v-else-if="!shown.length" class="small muted folder-empty">No templates match “{{ query.trim() }}”.</li>
      </ul>
      <div v-if="library.error" class="row prompt-library-unsaved" role="status">
        <span class="small muted">Not saved yet. The change stays for now.</span>
        <button type="button" class="secondary" @click="retry"><Icon name="retry" />Retry save</button>
      </div>
    </template>
    <PromptTemplateForm v-else-if="view === 'edit'" :key="editing?.id ?? 'new'" :templates="templates" :entry="editing" @save="save" @cancel="view = 'list'" />
    <PromptVariableForm v-else-if="filling" :body="filling.body" :variables="variablesOf(filling.body)" @submit="insert" @cancel="view = 'list'" />
  </AppDialog>
</template>
