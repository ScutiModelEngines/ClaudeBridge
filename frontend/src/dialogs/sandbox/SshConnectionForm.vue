<script setup lang="ts">
import {computed, reactive, ref} from "vue"
import type {SshConnection, SshFields} from "../../api/types"
import CopyButton from "../../ui/CopyButton.vue"
import SelectMenu from "../../ui/SelectMenu.vue"

// The fields of one connection. Without `entry` it makes a new one.
const props = defineProps<{entry?: SshConnection; hosts: string[]; publicKey: string; host: string; busy: boolean}>()
const emit = defineEmits<{save: [fields: SshFields]; back: []}>()

const FORGE_PORT = 29410
const forge = ref(props.entry?.forge ?? true)
const fields = reactive({
  name: props.entry?.name ?? "", host: props.entry?.host ?? props.host, port: props.entry?.port ?? FORGE_PORT,
  user: props.entry?.user ?? "", folder: props.entry && !props.entry.forge ? props.entry.folder : "", alias: props.entry?.alias ?? "",
})
const keys = computed(() => [{value: "", label: "ClaudeBridge's own key"},
  ...[...new Set([...props.hosts, ...(fields.alias ? [fields.alias] : [])])].map((alias) => ({value: alias, label: `ssh ${alias}, from your SSH config`}))])

function setKind(value: boolean) {
  if (forge.value === value) return
  forge.value = value
  if (fields.host === (value ? "" : props.host)) fields.host = value ? props.host : "" // the known server is Forge's
  if (fields.port === (value ? 22 : FORGE_PORT)) fields.port = value ? FORGE_PORT : 22
}
function submit() {
  const name = fields.name.trim()
  emit("save", forge.value
    ? {name, host: fields.host.trim(), port: fields.port, user: name, folder: "/workspace", alias: fields.alias}
    : {name, host: fields.host.trim(), port: fields.port, user: fields.user.trim(), folder: fields.folder.trim(), alias: fields.alias})
}
</script>

<template>
  <form class="ssh-form" @submit.prevent="submit">
    <div v-if="!entry" class="mode-switch" role="group" aria-label="Kind of server">
      <button type="button" :aria-pressed="forge" @click="setKind(true)">Forge sandbox</button>
      <button type="button" :aria-pressed="!forge" @click="setKind(false)">Other server</button>
    </div>
    <div class="ssh-fields">
      <label v-if="!entry" class="wide">{{ forge ? "Sandbox name" : "Name" }} <input v-model="fields.name" name="name" required autofocus maxlength="31"
        :placeholder="forge ? 'As Forge shows it, for example projects' : 'For example workstation'" autocapitalize="none" autocomplete="off" spellcheck="false"></label>
      <div v-if="hosts.length || fields.alias" class="field wide">Connect with <SelectMenu label="Connect with" :options="keys" :value="fields.alias" @update:value="fields.alias = $event" /></div>
      <template v-if="!fields.alias">
        <label>Server <input v-model="fields.host" name="host" required placeholder="For example myserver.local" autocapitalize="none" autocomplete="off" spellcheck="false"></label>
        <label>Port <input v-model.number="fields.port" name="port" type="number" min="1" max="65535" required placeholder="22"></label>
        <label v-if="!forge" class="wide">User <input v-model="fields.user" name="user" required placeholder="Your user name on the server" autocapitalize="none" autocomplete="off" spellcheck="false"></label>
      </template>
      <label v-if="!forge" class="wide">Project folder <input v-model="fields.folder" name="folder" required placeholder="For example /home/me/projects" autocapitalize="none" autocomplete="off" spellcheck="false">
        <span class="small muted">Sessions start here and can choose the folders inside.</span></label>
    </div>
    <div v-if="!fields.alias" class="ssh-key-part">
      <p v-if="forge" class="small muted">In Forge, open <strong>SSH keys</strong>, add this key and allow the sandbox.</p>
      <p v-else class="small muted">Add this key as a line of <code>~/.ssh/authorized_keys</code> on the server.</p>
      <div class="sandbox-key"><code>{{ publicKey }}</code><CopyButton label="Copy the key" :get-text="() => publicKey" /></div>
    </div>
    <p v-if="!forge" class="small muted">The server needs Python 3.9, Node.js 18 and npm. Claude works there with all rights of this user.</p>
    <p class="small muted">Only for the provider Claude: run <code>claude /login</code> once in a terminal there.</p>
    <div class="dialog-actions">
      <button type="button" :disabled="busy" @click="emit('back')">Back</button>
      <button type="submit" class="primary" :disabled="busy" :aria-busy="busy"><span>{{ entry ? "Save" : "Add" }}</span><span class="spinner" aria-hidden="true" :hidden="!busy"></span></button>
    </div>
  </form>
</template>
