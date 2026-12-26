<script setup lang="ts">
import {computed, inject, ref, watch} from "vue"
import type {SshConnection, SshFields, Transport} from "../../api/types"
import {TransportKey} from "../../store/types"
import {useLastCount} from "../../lib/last-count"
import AppDialog from "../../ui/AppDialog.vue"
import {askConfirm, useDialogs} from "../../ui/dialogs"
import Icon from "../../ui/Icon.vue"
import {answerSandbox, isSandbox, workspaceOf} from "./choose-sandbox"
import SshConnectionForm from "./SshConnectionForm.vue"
import {useSandboxes} from "./useSandboxes"

const api = inject(TransportKey) as Transport
const dialogs = useDialogs()
const open = computed(() => dialogs.state.sandbox?.open === true)
// The folder button and a new session ask for a connection; the ClaudeBridge menu only manages them.
const choosing = computed(() => typeof dialogs.state.sandbox?.payload === "string")
const current = computed(() => String(dialogs.state.sandbox?.payload ?? ""))
const {saved, working, status, saving, load, check, setUp, remove, forget, save} = useSandboxes(api)
const expected = useLastCount("ssh", () => saved.value?.connections.length, 1)

const view = ref<"list" | "add" | "edit">("list")
const name = ref("")
const entry = computed(() => saved.value?.connections.find((each) => each.name === name.value))
const heading = computed(() => view.value === "add" ? "Add an SSH connection" : view.value === "edit" ? name.value : "SSH connections")

watch(() => dialogs.state.sandbox, async (state) => {
  if (!state?.open) return
  view.value = "list"
  await load()
}, {immediate: true})

const address = ({alias, user, host, port, folder, detected}: SshConnection) =>
  detected ? "From your SSH config" : `${alias ? `ssh ${alias}` : `${user}@${host}:${port}`}, ${folder}`
const note = (each: SshConnection) => working.get(each.name) ?? status.get(each.name) ?? address(each)

function edit(chosen: string) {
  name.value = chosen
  view.value = "edit"
}
async function submit(fields: SshFields) {
  if (await save(fields, view.value === "edit" ? name.value : undefined)) view.value = "list"
}
async function confirmRemove() {
  const chosen = name.value
  if (await askConfirm({title: `Remove ${chosen}?`, text: "It leaves this list only. The server and its files stay. Its chats cannot go on until you add it again with the same name.",
    label: "Remove", run: async () => { await remove(chosen) }}) && !entry.value) view.value = "list"
}
function confirmForget() {
  const chosen = name.value
  void askConfirm({title: "Forget the server's identity?", text: "Do this only if you know why it changed, for example after a new installation. The next connection trusts whatever server answers at this address.",
    label: "Forget identity", run: async () => { await forget(chosen) }})
}
</script>

<template>
  <AppDialog id="sandbox-dialog" size="medium" labelledby="sandbox-heading" :open="open" @update:open="!$event && answerSandbox(null)">
    <div class="row spread">
      <h2 id="sandbox-heading">{{ heading }}</h2>
      <button type="button" class="icon-button modal-close" aria-label="Close" title="Close" autofocus @click="answerSandbox(null)"><Icon name="close" /></button>
    </div>
    <div v-if="view === 'list'" class="sandbox-body">
      <p class="small muted sandbox-note">Claude and its commands run on the server or Forge sandbox you choose. The models and their keys stay in ClaudeBridge.</p>
      <ul class="sandbox-list" :aria-busy="!saved">
        <li v-if="isSandbox(current)">
          <button type="button" class="folder-row" @click="answerSandbox('')"><Icon name="undo" /><span>This computer</span></button>
        </li>
        <template v-if="!saved">
          <li class="sr-only" role="status">Loading connections</li>
          <li v-for="n in expected" :key="n" class="sandbox-row" aria-hidden="true">
            <span class="folder-row"><Icon name="terminal" /><span class="sandbox-name"><span class="skeleton-value" /><span class="small"><span class="skeleton-value" /></span></span></span>
            <button type="button" class="icon-button" disabled><Icon name="pulse" /></button>
            <button type="button" class="icon-button" disabled><Icon name="gear" /></button>
          </li>
          <li v-if="!expected" class="small folder-empty" aria-hidden="true"><span class="skeleton-value" /></li>
        </template>
        <li v-for="each in saved?.connections" :key="each.name" class="sandbox-row">
          <button type="button" class="folder-row" :disabled="choosing && working.has(each.name)"
            @click="choosing ? answerSandbox(workspaceOf(each.name)) : edit(each.name)">
            <span v-if="working.has(each.name)" class="spinner" aria-hidden="true"></span><Icon v-else :name="each.forge ? 'sandbox' : 'terminal'" />
            <span class="sandbox-name">{{ each.name }}<span class="small muted" role="status">{{ note(each) }}</span></span>
          </button>
          <button type="button" class="icon-button" :disabled="working.has(each.name)" :aria-label="`Test ${each.name}`"
            title="Test the connection" @click="check(each.name)"><Icon name="pulse" /></button>
          <button type="button" class="icon-button" :aria-label="`Settings of ${each.name}`" title="Settings" @click="edit(each.name)"><Icon name="gear" /></button>
        </li>
        <li v-if="saved && !saved.connections.length" class="small muted folder-empty">No connections yet.</li>
      </ul>
      <button type="button" class="primary sandbox-new" :disabled="!saved" @click="view = 'add'">Add a connection</button>
    </div>
    <div v-else-if="saved" class="sandbox-body">
      <div v-if="view === 'edit' && entry" class="ssh-tools">
        <p class="small muted" role="status">{{ note(entry) }}</p>
        <div class="row wrap">
          <button type="button" :disabled="working.has(name)" @click="check(name)"><Icon name="pulse" />Test connection</button>
          <button type="button" :disabled="working.has(name)" title="Install or update Claude Code there" @click="setUp(name)"><Icon name="retry" />Set up</button>
          <button v-if="!entry.alias" type="button" :disabled="working.has(name)" @click="confirmForget"><Icon name="key" />Forget server identity</button>
          <button v-if="!entry.detected" type="button" :disabled="working.has(name)" @click="confirmRemove"><Icon name="trash" />Remove</button>
        </div>
      </div>
      <SshConnectionForm v-if="view === 'add' || (entry && !entry.detected)" :key="view + name" :entry="view === 'edit' ? entry : undefined" :hosts="saved.hosts" :public-key="saved.key"
        :host="saved.connections.find((each) => each.forge && each.host)?.host ?? ''" :busy="saving" @save="submit" @back="view = 'list'" />
      <div v-else class="dialog-actions"><button type="button" @click="view = 'list'">Back</button></div>
    </div>
  </AppDialog>
</template>
