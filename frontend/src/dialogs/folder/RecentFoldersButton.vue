<script setup lang="ts">
import {ref, useId} from "vue"
import Icon from "../../ui/Icon.vue"
import MenuPopover from "../../ui/MenuPopover.vue"
import {isSandbox} from "../sandbox/choose-sandbox"
import {recentFolders} from "./recent-folders"

// `anchor` is the field: the menu opens under it, as wide as it is.
defineProps<{value: string; anchor?: HTMLElement}>()
const emit = defineEmits<{choose: [folder: string]}>()
const button = ref<HTMLButtonElement>()
const menu = ref<InstanceType<typeof MenuPopover>>()
const expanded = ref(false)
const menuId = useId()

function choose(folder: string) {
  menu.value?.close()
  button.value?.focus()
  emit("choose", folder)
}
function onKey(event: KeyboardEvent) {
  if (event.key !== "ArrowDown") return
  event.preventDefault()
  menu.value?.open(button.value)
  menu.value?.focusFirst()
}
</script>

<template>
  <button ref="button" type="button" class="icon-button" data-recent :disabled="!recentFolders.length" aria-label="Recent folders"
    :title="recentFolders.length ? 'Recent folders' : 'No recent folders yet'" :aria-expanded="expanded" :popovertarget="menuId" @keydown="onKey"><Icon name="clock" /></button>
  <MenuPopover :id="menuId" ref="menu" class="recent-folders" :anchor="anchor" fit aria-label="Recent folders" @toggle="expanded = $event">
    <button v-for="folder in recentFolders" :key="folder" type="button" :title="folder" :aria-pressed="folder === value"
      @click="choose(folder)"><Icon :name="isSandbox(folder) ? 'sandbox' : 'folder'" />{{ folder }}</button>
  </MenuPopover>
</template>
