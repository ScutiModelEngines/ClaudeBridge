<script setup lang="ts">
import {computed, onUnmounted} from "vue"
import type {Attachment} from "../api/types"
import {useDialogs} from "../ui/dialogs"
import AppDialog from "../ui/AppDialog.vue"
import Icon from "../ui/Icon.vue"
import {press} from "../ui/usePress"

type PreviewFile = Attachment & {media_type?: string}

const dialogs = useDialogs()
const open = computed(() => dialogs.state["attachment-preview"]?.open === true)
const preview = computed(() => (dialogs.state["attachment-preview"]?.payload ?? null) as PreviewFile | null)
const downloadTimers = new Map<string, ReturnType<typeof setTimeout>>()

onUnmounted(() => {
  for (const [href, timer] of downloadTimers) {
    clearTimeout(timer)
    URL.revokeObjectURL(href)
  }
})

function attachmentType(file: PreviewFile): string {
  return file.media_type ?? file.type ?? "text/plain"
}
function onOpenChange(value: boolean) {
  if (!value) dialogs.close("attachment-preview")
}
function close() {
  dialogs.close("attachment-preview")
}

async function download(event: MouseEvent) {
  const button = event.currentTarget as HTMLElement | null
  const file = preview.value
  if (!button || !file) return
  await press(button, () => {
    let href: string
    let created = false
    if (file.data) href = "data:" + attachmentType(file) + ";base64," + file.data
    else {
      href = URL.createObjectURL(new Blob([file.text ?? ""], {type: "text/plain"}))
      created = true
    }
    const link = document.createElement("a")
    link.href = href
    link.download = file.name || "attachment"
    link.hidden = true
    document.body.append(link)
    link.click()
    link.remove()
    if (created) downloadTimers.set(href, setTimeout(() => {
      URL.revokeObjectURL(href)
      downloadTimers.delete(href)
    }, 1000))
  }, {done: "Saved", fail: "Failed"})
}
</script>

<template>
  <AppDialog id="attachment-preview" size="large" labelledby="attachment-preview-name" :open="open" @update:open="onOpenChange">
    <form @submit.prevent="close">
      <div class="row spread">
        <h2 id="attachment-preview-name">{{ preview?.name ?? "" }}</h2>
        <div class="row">
          <button type="button" class="secondary" id="attachment-preview-download" @click="download">Download</button>
          <button type="submit" class="icon-button modal-close" aria-label="Close preview" title="Close preview" autofocus><Icon name="close" /></button>
        </div>
      </div>
      <div class="attachment-preview-body" id="attachment-preview-body">
        <template v-if="preview">
          <img v-if="preview.data" :src="'data:' + attachmentType(preview) + ';base64,' + preview.data" :alt="preview.name">
          <pre v-else>{{ preview.text ?? "" }}</pre>
        </template>
      </div>
    </form>
  </AppDialog>
</template>
