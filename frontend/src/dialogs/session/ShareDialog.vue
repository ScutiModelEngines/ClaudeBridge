<script setup lang="ts">
import {computed, inject, ref, watch} from "vue"
import type {Store} from "../../store/types"
import {StoreKey} from "../../store/types"
import {useDialogs} from "../../ui/dialogs"
import AppDialog from "../../ui/AppDialog.vue"
import CopyButton from "../../ui/CopyButton.vue"
import Icon from "../../ui/Icon.vue"

const store = inject(StoreKey) as Store
const dialogs = useDialogs()
const open = computed(() => dialogs.state.share?.open === true)
// Shares the info dialog's look, so it takes that id only while it shows.
const mounted = ref(false)
const link = ref("")
const input = ref<HTMLInputElement>()

watch(open, (value) => {
  if (!value) return
  const url = new URL(location.href)
  url.searchParams.set("session", store.state.activeId ?? "")
  link.value = url.href
  mounted.value = true
}, {immediate: true})

// Selected on every copy, so Ctrl+C still works when the clipboard refuses.
function text(): string {
  input.value?.select()
  return link.value
}
function onOpenChange(value: boolean) {
  if (!value) dialogs.close("share")
}
</script>

<template>
  <AppDialog :id="mounted ? 'info-dialog' : undefined" labelledby="info-title" :open="open" @update:open="onOpenChange" @close="mounted = open">
    <template v-if="mounted">
      <div class="row spread">
        <h2 id="info-title">Share session</h2>
        <button type="button" class="icon-button modal-close" data-close="info-dialog" aria-label="Close" title="Close" autofocus @click="dialogs.close('share')"><Icon name="close" /></button>
      </div>
      <p id="info-copy">Copy this link to reopen this session in ClaudeBridge.</p>
      <div id="info-link-row" class="field-with-button">
        <input id="info-link" ref="input" :value="link" aria-label="Session link" readonly>
        <CopyButton label="Copy link" :get-text="text" />
      </div>
    </template>
  </AppDialog>
</template>
