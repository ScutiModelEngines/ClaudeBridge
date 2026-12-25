<script setup lang="ts">
import {computed, inject, ref, watch} from "vue"
import type {Transport} from "../../api/types"
import {TransportKey} from "../../store/types"
import AppDialog from "../../ui/AppDialog.vue"
import CopyButton from "../../ui/CopyButton.vue"
import {askConfirm, useDialogs} from "../../ui/dialogs"
import Icon from "../../ui/Icon.vue"
import {answerSandbox, isSandbox, workspaceOf} from "./choose-sandbox"
import {useSandboxes} from "./useSandboxes"

const api = inject(TransportKey) as Transport
const dialogs = useDialogs()
const open = computed(() => dialogs.state.sandbox?.open === true)
const current = computed(() => String(dialogs.state.sandbox?.payload ?? ""))
const {saved, working, ready, adding, load, setUp, add, remove} = useSandboxes(api)

const host = ref("")
const port = ref(29410)
const name = ref("")
const showAdd = ref(false)

watch(() => dialogs.state.sandbox, async (state) => {
  if (!state?.open) return
  name.value = ""
  await load()
  if (!saved.value) return
  host.value ||= saved.value.host
  port.value = saved.value.port
  showAdd.value = !saved.value.sandboxes.length
}, {immediate: true})

async function submit() {
  const sandbox = name.value.trim()
  if (adding.value || !host.value.trim() || !sandbox) return
  if (await add({host: host.value.trim(), port: port.value, sandbox})) {
    name.value = ""
    showAdd.value = false
  }
}
function confirmRemove(sandbox: string) {
  void askConfirm({title: `Remove ${sandbox}?`, text: "It leaves this list only. The sandbox and its files stay in Forge.",
    label: "Remove", run: () => remove(sandbox)})
}
</script>

<template>
  <AppDialog id="sandbox-dialog" size="medium" labelledby="sandbox-heading" :open="open" @update:open="!$event && answerSandbox(null)">
    <div class="row spread">
      <h2 id="sandbox-heading">Forge sandboxes</h2>
      <button type="button" class="icon-button modal-close" aria-label="Close" title="Close" autofocus @click="answerSandbox(null)"><Icon name="close" /></button>
    </div>
    <p class="small muted sandbox-note">Claude and its commands run in the sandbox you choose. The models and their keys stay in ClaudeBridge.</p>
    <div class="sandbox-body">
      <ul class="sandbox-list" :aria-busy="!saved">
        <li v-if="isSandbox(current)">
          <button type="button" class="folder-row" @click="answerSandbox('')"><Icon name="undo" /><span>This computer</span></button>
        </li>
        <li v-if="!saved" class="sandbox-loading"><span class="spinner" aria-hidden="true"></span><span class="small muted">Loading sandboxes</span></li>
        <li v-for="sandbox in saved?.sandboxes" :key="sandbox" class="sandbox-row">
          <button type="button" class="folder-row" :disabled="working.has(sandbox)" @click="answerSandbox(workspaceOf(sandbox))">
            <span v-if="working.has(sandbox)" class="spinner" aria-hidden="true"></span><Icon v-else name="sandbox" />
            <span>{{ sandbox }}</span><span class="small muted" role="status">{{ working.has(sandbox) ? "Connecting and setting up" : ready.has(sandbox) ? `Ready, Claude Code ${ready.get(sandbox)}` : saved!.detected.includes(sandbox) ? "From your SSH config" : "" }}</span>
          </button>
          <button type="button" class="icon-button" :disabled="working.has(sandbox)" :aria-label="`Check and set up ${sandbox}`"
            title="Check the connection and install Claude Code" @click="setUp(sandbox)"><Icon name="retry" /></button>
          <button v-if="!saved!.detected.includes(sandbox)" type="button" class="icon-button" :disabled="working.has(sandbox)" :aria-label="`Remove ${sandbox}`"
            title="Remove from this list" @click="confirmRemove(sandbox)"><Icon name="trash" /></button>
        </li>
        <li v-if="saved && !saved.sandboxes.length" class="small muted folder-empty">No sandboxes yet. Add one below.</li>
      </ul>
      <details v-if="saved" class="sandbox-add" :open="showAdd" @toggle="showAdd = ($event.target as HTMLDetailsElement).open">
        <summary>Add a sandbox</summary>
        <ol>
          <li>In Forge, create the sandbox if you do not have it yet.</li>
          <li>In Forge, open <strong>SSH keys</strong>, add this key and allow the sandbox:
            <div class="sandbox-key"><code>{{ saved.key }}</code><CopyButton label="Copy the key" :get-text="() => saved!.key" /></div>
          </li>
          <li>Enter where Forge runs and the sandbox's name. The first setup installs Claude Code there and can take a few minutes.
            <form class="sandbox-form" @submit.prevent="submit">
              <label>Server <input v-model="host" required placeholder="For example myserver.local" autocapitalize="none" autocomplete="off" spellcheck="false"></label>
              <label>SSH port <input v-model.number="port" type="number" min="1" max="65535" required></label>
              <label>Sandbox name <input v-model="name" required placeholder="For example projects" autocapitalize="none" autocomplete="off" spellcheck="false"></label>
              <button type="submit" class="primary" :disabled="adding" :aria-busy="adding"><span>Add</span><span class="spinner" aria-hidden="true" :hidden="!adding"></span></button>
            </form>
          </li>
          <li>Only for the provider Claude: open the sandbox's terminal in Forge, run <code>claude /login</code> and sign in. The other models need no sign-in there.</li>
        </ol>
      </details>
    </div>
  </AppDialog>
</template>
