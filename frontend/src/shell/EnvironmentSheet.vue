<script setup lang="ts">
import AppDialog from "../ui/AppDialog.vue"
import {useDialogs} from "../ui/dialogs"
import {useSidePanel} from "./panel-state"

// Empty on purpose: on a narrow screen SidePanel teleports itself into this dialog.
const panel = useSidePanel()
const dialogs = useDialogs()

function onOpen(open: boolean) {
  if (open) return
  if (panel.sheetOpen.value) dialogs.close("environment")
  panel.sheetDismissed()
}
</script>

<template>
  <AppDialog id="environment-sheet" label="Sessions and activity" :open="panel.sheetOpen.value" @update:open="onOpen" />
</template>
