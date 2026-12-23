<script setup lang="ts">
import {computed, inject, ref, watch} from "vue"
import type {SessionRow} from "../../api/types"
import type {Store} from "../../store/types"
import {StoreKey} from "../../store/types"
import {useDialogs} from "../../ui/dialogs"
import AppDialog from "../../ui/AppDialog.vue"
import type {NewSessionStart} from "./new-session"
import NewSessionForm from "./NewSessionForm.vue"

const emit = defineEmits<{created: [session: SessionRow]}>()
const store = inject(StoreKey) as Store
const dialogs = useDialogs()
const open = computed(() => dialogs.state["new-session"]?.open === true)
// The form lives only while the dialog shows: each open starts afresh, and its ids never double the welcome form's.
const mounted = ref(false)
const start = computed(() => dialogs.state["new-session"]?.payload as NewSessionStart | undefined)

watch(open, (value) => { if (value) mounted.value = true }, {immediate: true})
// Closing the last session hands the form to the welcome screen.
watch(() => store.state.sessions.length, (count) => { if (!count && open.value) dialogs.close("new-session") })

function onOpenChange(value: boolean) {
  if (!value) dialogs.close("new-session")
}
function onCreated(session: SessionRow) {
  dialogs.close("new-session")
  emit("created", session)
}
</script>

<template>
  <AppDialog id="new-session" size="small" labelledby="new-heading" :open="open" @update:open="onOpenChange" @close="mounted = open">
    <h2 id="new-heading">New session</h2>
    <NewSessionForm v-if="mounted" :folder="start?.folder" :resume="start?.resume" @created="onCreated" />
  </AppDialog>
</template>
