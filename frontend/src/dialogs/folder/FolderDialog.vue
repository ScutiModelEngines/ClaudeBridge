<script setup lang="ts">
import {computed, inject, nextTick, ref, watch} from "vue"
import type {FolderListing, Transport} from "../../api/types"
import {TransportKey} from "../../store/types"
import {useDialogs} from "../../ui/dialogs"
import AppDialog from "../../ui/AppDialog.vue"
import Icon from "../../ui/Icon.vue"
import {toastError} from "../../ui/toasts"
import {answerFolder} from "./choose-folder"

const api = inject(TransportKey) as Transport
const dialogs = useDialogs()
const open = computed(() => dialogs.state.folder?.open === true)

const shown = ref<FolderListing>()
const loading = ref<string>() // the path being opened, or "new"
const name = ref("")
let opening = 0
const useButton = ref<HTMLButtonElement>()

watch(() => dialogs.state.folder, (state) => {
  if (!state?.open) return
  opening++
  shown.value = state.payload as FolderListing
  loading.value = undefined
  name.value = ""
}, {immediate: true})

async function show(path: string, folderName?: string) {
  if (loading.value) return
  const version = opening
  loading.value = folderName ? "new" : path
  try {
    const {listing} = await api.pickFolder(path, folderName)
    if (!listing || version !== opening) return
    shown.value = listing
    name.value = ""
  } catch (failure) {
    if (open.value && version === opening) toastError(failure)
  } finally {
    if (version === opening) loading.value = undefined
  }
  await nextTick()
  // The pressed row is gone: Enter now takes the folder that was opened.
  if (open.value && document.activeElement === document.body) useButton.value?.focus()
}

function create() {
  if (shown.value && name.value.trim()) void show(shown.value.path, name.value.trim())
}
</script>

<template>
  <AppDialog id="folder-dialog" size="medium" labelledby="folder-heading" :open="open" @update:open="!$event && answerFolder(null)">
    <div class="row spread">
      <h2 id="folder-heading">Choose a folder</h2>
      <button type="button" class="icon-button modal-close" aria-label="Close" title="Close" @click="answerFolder(null)"><Icon name="close" /></button>
    </div>
    <p class="folder-path" role="status">{{ shown?.path }}</p>
    <ul class="folder-list" :aria-busy="!!loading">
      <li v-if="shown?.parent">
        <button type="button" class="folder-row" @click="show(shown.parent)">
          <span v-if="loading === shown.parent" class="spinner" aria-hidden="true"></span><Icon v-else name="undo" /><span>Up one folder</span>
        </button>
      </li>
      <li v-for="folder in shown?.folders" :key="folder.path">
        <button type="button" class="folder-row" @click="show(folder.path)">
          <span v-if="loading === folder.path" class="spinner" aria-hidden="true"></span><Icon v-else name="folder" /><span>{{ folder.name }}</span>
        </button>
      </li>
      <li v-if="shown && !shown.folders.length" class="small muted folder-empty">No folders in here yet.</li>
    </ul>
    <form class="folder-new row" @submit.prevent="create">
      <input v-model="name" aria-label="Name of a new folder" placeholder="New folder, for example my-app" autocapitalize="none" autocomplete="off" spellcheck="false">
      <button type="submit" class="secondary" :disabled="!name.trim() || !!loading">Create</button>
    </form>
    <div class="dialog-actions">
      <button type="button" @click="answerFolder(null)">Cancel</button>
      <button ref="useButton" type="button" class="primary" autofocus :disabled="!!loading" @click="answerFolder(shown?.path ?? null)">Use this folder</button>
    </div>
  </AppDialog>
</template>
