<script setup lang="ts">
import {computed, onMounted, ref} from "vue"
import type {McpFields, McpPrefill, McpServer, McpStrategy} from "../api/types"
import Icon from "../ui/Icon.vue"
import SecretField from "../ui/SecretField.vue"
import SelectMenu from "../ui/SelectMenu.vue"

// The fields of one server the user added. Without `entry` it makes a new one, from `prefill` when the marketplace found its config.
const props = defineProps<{entry?: McpServer; prefill?: McpPrefill | null; busy: boolean}>()
const emit = defineEmits<{save: [name: string, fields: McpFields]; back: []; remove: []}>()

const TRANSPORTS = [{value: "http", label: "HTTP"}, {value: "sse", label: "SSE, for older servers"}]
const STRATEGIES = [{value: "priority", label: "Priority, first account first"}, {value: "round-robin", label: "Round-robin, next account each session"}]
interface Secret { id: number; name: string; value: string; saved: boolean }
interface Account { id: number; name: string; secrets: Secret[] }

const source = props.prefill?.fields ?? null
let nextId = 0
function rowAccounts(entry: McpServer): Account[] {
  if (entry.accounts?.length) {
    return entry.accounts.map((account) => ({id: nextId++, name: account.name,
      secrets: account.secrets.map((secret) => ({id: nextId++, name: secret, value: "", saved: true}))}))
  }
  return [{id: nextId++, name: "Default", secrets: (entry.secrets ?? []).map((secret) => ({id: nextId++, name: secret, value: "", saved: true}))}]
}
function prefillAccounts(fields: McpFields): Account[] {
  const secrets = Object.entries(fields.secrets ?? {}).map(([secret, value]) => ({id: nextId++, name: secret, value, saved: false}))
  return [{id: nextId++, name: "Default", secrets}]
}

const form = ref<HTMLFormElement>()
onMounted(() => form.value?.querySelector<HTMLInputElement>("input")?.focus())

const local = ref((props.entry?.kind ?? source?.kind ?? "command") === "command")
const transport = ref<string>((props.entry?.kind ?? source?.kind) === "sse" ? "sse" : "http")
const name = ref(props.entry?.name ?? props.prefill?.name ?? "")
const command = ref(props.entry?.command ?? source?.command ?? "")
const args = ref((props.entry?.args ?? source?.args ?? []).join("\n"))
const url = ref(props.entry?.url ?? source?.url ?? "")
const strategy = ref<McpStrategy>(props.entry?.strategy ?? "priority")
const accounts = ref<Account[]>(props.entry ? rowAccounts(props.entry) : source ? prefillAccounts(source) : [{id: nextId++, name: "Default", secrets: []}])
const secretLabel = computed(() => local.value ? "Variable" : "Header")

function addAccount() {
  accounts.value.push({id: nextId++, name: `Account ${accounts.value.length + 1}`, secrets: [{id: nextId++, name: "", value: "", saved: false}]})
}

function submit() {
  const built = accounts.value
    .map((account, index) => ({name: account.name.trim() || `Account ${index + 1}`,
      secrets: Object.fromEntries(account.secrets.filter((secret) => secret.name.trim()).map((secret) => [secret.name.trim(), secret.value]))}))
    .filter((account) => Object.keys(account.secrets).length || accounts.value.length > 1)
  const list = built.length ? built : [{name: "Default", secrets: {}}]
  const base = local.value
    ? {kind: "command" as const, command: command.value.trim(), args: args.value.split("\n").map((line) => line.trim()).filter(Boolean)}
    : {kind: transport.value as McpFields["kind"], url: url.value.trim()}
  const fields: McpFields = list.length === 1 && strategy.value === "priority"
    ? {...base, secrets: list[0].secrets}
    : {...base, accounts: list, strategy: strategy.value}
  emit("save", name.value.trim(), fields)
}
</script>

<template>
  <form ref="form" class="mcp-form" @submit.prevent="submit">
    <div class="mode-switch" role="group" aria-label="Kind of server">
      <button type="button" :aria-pressed="local" @click="local = true">Command</button>
      <button type="button" :aria-pressed="!local" @click="local = false">URL</button>
    </div>
    <label v-if="!entry">Name <input v-model="name" name="name" required maxlength="32" pattern="[A-Za-z0-9][A-Za-z0-9_\-]*"
      title="Letters, digits, - and _" placeholder="For example github" autocapitalize="none" autocomplete="off" spellcheck="false"></label>
    <p v-if="prefill" class="small muted">From <a :href="prefill.repo_url" target="_blank" rel="noopener">{{ prefill.repo }}</a>. Check its README for the setup steps.</p>
    <template v-if="local">
      <label>Command <input v-model="command" name="command" required placeholder="For example npx" autocapitalize="none" autocomplete="off" spellcheck="false"></label>
      <label>Arguments, one per line <textarea v-model="args" name="args" rows="4" placeholder="-y&#10;some-mcp-server" autocapitalize="none" autocomplete="off" spellcheck="false"></textarea></label>
      <p class="small muted">The command runs on this computer with your rights. Add only servers you trust.</p>
    </template>
    <template v-else>
      <label>URL <input v-model="url" name="url" type="url" required placeholder="https://example.com/mcp" autocomplete="off" spellcheck="false"></label>
      <div class="mcp-transport">Transport <SelectMenu label="Transport" :options="TRANSPORTS" :value="transport" @update:value="transport = $event" /></div>
    </template>
    <fieldset class="mcp-secrets">
      <legend>Accounts</legend>
      <p class="small muted">Values are saved encrypted and never shown again. A second account is used by the strategy below instead of the first, each time a session starts.</p>
      <div v-for="(account, accountIndex) in accounts" :key="account.id" class="mcp-account">
        <div class="mcp-account-head">
          <label>Account name <input v-model="account.name" required maxlength="40" placeholder="Default" autocapitalize="off" autocomplete="off" spellcheck="false"></label>
          <button v-if="accounts.length > 1" type="button" class="icon-button" :aria-label="`Remove account ${account.name || accountIndex + 1}`" title="Remove account" @click="accounts.splice(accountIndex, 1)"><Icon name="trash" /></button>
        </div>
        <div v-for="(secret, index) in account.secrets" :key="secret.id" class="mcp-secret">
          <label>{{ secretLabel }} <input v-model="secret.name" required :placeholder="local ? 'API_KEY' : 'Authorization'" autocapitalize="none" autocomplete="off" spellcheck="false"
            @input="secret.saved = false"></label>
          <SecretField v-model="secret.value" label="Value" :placeholder="secret.saved ? 'Saved. Leave empty to keep' : local ? '' : 'Bearer ...'" autocomplete="new-password" />
          <button type="button" class="icon-button" :aria-label="`Remove ${secret.name || secretLabel}`" title="Remove" @click="account.secrets.splice(index, 1)"><Icon name="trash" /></button>
        </div>
        <button type="button" class="mcp-secret-add" @click="account.secrets.push({id: nextId++, name: '', value: '', saved: false})">Add {{ secretLabel.toLowerCase() }}</button>
      </div>
      <button type="button" class="mcp-account-add" @click="addAccount">Add account</button>
    </fieldset>
    <div v-if="accounts.length > 1" class="mcp-strategy">
      <span class="connections-label">With several accounts</span>
      <SelectMenu label="Account strategy" :options="STRATEGIES" :value="strategy" @update:value="strategy = $event as McpStrategy" />
    </div>
    <div class="dialog-actions">
      <button v-if="entry" type="button" class="icon-button mcp-remove" :aria-label="`Remove ${entry.name}`" title="Remove server" :disabled="busy" @click="emit('remove')"><Icon name="trash" /></button>
      <button type="button" :disabled="busy" @click="emit('back')">Back</button>
      <button type="submit" class="primary" :disabled="busy" :aria-busy="busy"><span>{{ entry ? "Save" : (prefill ? "Add server" : "Add") }}</span><span class="spinner" aria-hidden="true" :hidden="!busy"></span></button>
    </div>
  </form>
</template>
