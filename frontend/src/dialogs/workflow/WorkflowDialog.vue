<script setup lang="ts">
import {computed, inject, ref, watch} from "vue"
import type {ProviderRow, Transport, WorkflowChange, WorkflowTask} from "../../api/types"
import type {Store} from "../../store/types"
import {StoreKey, TransportKey} from "../../store/types"
import {useLastCount} from "../../lib/last-count"
import {useDialogs} from "../../ui/dialogs"
import AppDialog from "../../ui/AppDialog.vue"
import Icon from "../../ui/Icon.vue"
import {toast, toastError} from "../../ui/toasts"
import WorkflowAddForm from "./WorkflowAddForm.vue"
import WorkflowImportForm from "./WorkflowImportForm.vue"
import WorkflowTaskList from "./WorkflowTaskList.vue"

const store = inject(StoreKey) as Store
const api = inject(TransportKey) as Transport
const dialogs = useDialogs()
const open = computed(() => dialogs.state.workflow?.open === true)

const parentId = ref<string | null>(null)
const sessionProvider = ref("")
const providers = ref<ProviderRow[]>([])
const tasks = ref<WorkflowTask[]>([])
const status = ref("")
const busy = ref(false)
const view = ref<"list" | "create">("create")
const mode = ref<"add" | "import">("add")
const addKey = ref(0)
const importKey = ref(0)
const loading = ref(false)
const expected = useLastCount("tasks", () => loading.value || !parentId.value ? undefined : tasks.value.length, 0)
let requestId = 0

const listing = computed(() => view.value === "list")
const toggleLabel = computed(() => (listing.value ? "Create task" : "Show task list"))

async function change(payload: WorkflowChange): Promise<boolean> {
  const id = parentId.value
  if (busy.value || !id) return false
  const stamp = ++requestId
  busy.value = true
  status.value = "Saving…"
  try {
    const next = await api.changeWorkflow(id, payload)
    if (stamp !== requestId || id !== parentId.value) return false
    tasks.value = next
    if (payload.action === "add") addKey.value++
    if (payload.action === "import") importKey.value++
    status.value = "Saved."
    if (payload.action === "add" || payload.action === "import") view.value = "list"
    return true
  } catch (failure) {
    if (stamp === requestId) {
      status.value = ""
      toastError(failure)
    }
    return false
  } finally {
    if (stamp === requestId) busy.value = false
  }
}

async function openDialog() {
  const id = store.state.activeId
  if (!id || busy.value) {
    dialogs.close("workflow")
    return
  }
  if (parentId.value !== id) {
    tasks.value = []
    providers.value = []
    addKey.value++
    loading.value = true
    view.value = expected.value ? "list" : "create"
  }
  parentId.value = id
  sessionProvider.value = store.state.byId[id]?.meta.provider ?? ""
  const stamp = ++requestId
  status.value = ""
  busy.value = true
  try {
    if (!providers.value.length) {
      try { providers.value = await store.actions.loadProviders() } catch { /* the lists stay empty; the server still checks */ }
    }
    const next = await api.getWorkflow(id)
    if (stamp === requestId) {
      tasks.value = next
      loading.value = false
      status.value = ""
      view.value = next.length ? "list" : "create"
    }
  } catch (failure) {
    if (stamp === requestId) {
      if (loading.value) parentId.value = null // the next opening starts over
      loading.value = false
      status.value = "Could not load. Close this window and open it again."
      toastError(failure)
    }
  } finally {
    if (stamp === requestId) busy.value = false
  }
}

watch(open, (value) => {
  if (value) void openDialog()
}, {immediate: true})
</script>

<template>
  <AppDialog id="workflow-dialog" size="large" labelledby="workflow-heading" :open="open" @update:open="(value) => !value && dialogs.close('workflow')">
    <div class="dialog-body">
      <div class="row spread">
        <div class="row">
          <h2 id="workflow-heading">Task workflow</h2>
          <button type="button" class="icon-button workflow-info" popovertarget="workflow-bypass-pop" aria-label="About task permissions" title="About task permissions"><Icon name="info" /></button>
          <div id="workflow-bypass-pop" class="workflow-info-pop small" popover>Every task session runs with bypass permissions: it makes file and shell changes without asking. Review each task's result before approving it.</div>
        </div>
        <button type="button" class="icon-button modal-close" data-dismiss aria-label="Close" title="Close" @click="dialogs.close('workflow')"><Icon name="close" /></button>
      </div>
      <div class="row workflow-bar">
        <button type="button" class="icon-button" :aria-label="toggleLabel" :title="toggleLabel" @click="view = listing ? 'create' : 'list'"><Icon :name="listing ? 'plus' : 'list'" /></button>
        <div v-show="!listing" class="mode-switch" role="group" aria-label="Add tasks">
          <button type="button" :aria-pressed="mode === 'add'" @click="mode = 'add'">Add task</button>
          <button type="button" :aria-pressed="mode === 'import'" @click="mode = 'import'">Import task plan</button>
        </div>
      </div>
      <p role="status" class="small muted" data-status>{{ status }}</p>
      <WorkflowTaskList v-show="listing" :tasks="tasks" :busy="busy" :awaited="loading ? expected : 0" :change="change" @create="view = 'create'" />
      <WorkflowAddForm v-show="!listing && mode === 'add'" :key="addKey" :tasks="tasks" :providers="providers" :session-provider="sessionProvider" :busy="busy" @add="change" />
      <WorkflowImportForm v-show="!listing && mode === 'import'" :key="importKey" :busy="busy" @import="(plan) => change({action: 'import', plan})" @invalid="toast('error', 'Enter a valid JSON array.')" />
    </div>
  </AppDialog>
</template>
