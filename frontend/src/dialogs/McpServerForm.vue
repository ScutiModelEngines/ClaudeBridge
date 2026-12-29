<script setup lang="ts">
import {computed, onMounted, reactive, ref} from "vue"
import type {McpFields, McpServer} from "../api/types"
import Icon from "../ui/Icon.vue"
import SecretField from "../ui/SecretField.vue"
import SelectMenu from "../ui/SelectMenu.vue"

// The fields of one server the user added. Without `entry` it makes a new one.
const props = defineProps<{entry?: McpServer; busy: boolean}>()
const emit = defineEmits<{save: [name: string, fields: McpFields]; back: []; remove: []}>()

const TRANSPORTS = [{value: "http", label: "HTTP"}, {value: "sse", label: "SSE, for older servers"}]
interface Secret { id: number; name: string; value: string; saved: boolean }

const form = ref<HTMLFormElement>()
onMounted(() => form.value?.querySelector<HTMLInputElement>("input")?.focus())

let nextId = 0
const local = ref((props.entry?.kind ?? "command") === "command")
const transport = ref<string>(props.entry?.kind === "sse" ? "sse" : "http")
const name = ref(props.entry?.name ?? "")
const command = ref(props.entry?.command ?? "")
const args = ref((props.entry?.args ?? []).join("\n"))
const url = ref(props.entry?.url ?? "")
const secrets = reactive<Secret[]>((props.entry?.secrets ?? []).map((each) => ({id: nextId++, name: each, value: "", saved: true})))
const secretLabel = computed(() => local.value ? "Variable" : "Header")

function submit() {
  const values = Object.fromEntries(secrets.filter((each) => each.name.trim()).map((each) => [each.name.trim(), each.value]))
  emit("save", name.value.trim(), local.value
    ? {kind: "command", command: command.value.trim(), args: args.value.split("\n").map((line) => line.trim()).filter(Boolean), secrets: values}
    : {kind: transport.value as McpFields["kind"], url: url.value.trim(), secrets: values})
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
      <legend>{{ local ? "Environment variables" : "Headers" }}</legend>
      <p class="small muted">Values are saved encrypted and never shown again.</p>
      <div v-for="(secret, index) in secrets" :key="secret.id" class="mcp-secret">
        <label>{{ secretLabel }} <input v-model="secret.name" required :placeholder="local ? 'API_KEY' : 'Authorization'" autocapitalize="none" autocomplete="off" spellcheck="false"
          @input="secret.saved = false"></label>
        <SecretField v-model="secret.value" label="Value" :placeholder="secret.saved ? 'Saved. Leave empty to keep' : local ? '' : 'Bearer ...'" autocomplete="new-password" />
        <button type="button" class="icon-button" :aria-label="`Remove ${secret.name || secretLabel}`" title="Remove" @click="secrets.splice(index, 1)"><Icon name="trash" /></button>
      </div>
      <button type="button" class="mcp-secret-add" @click="secrets.push({id: nextId++, name: '', value: '', saved: false})">Add {{ secretLabel.toLowerCase() }}</button>
    </fieldset>
    <div class="dialog-actions">
      <button v-if="entry" type="button" class="icon-button mcp-remove" :aria-label="`Remove ${entry.name}`" title="Remove server" :disabled="busy" @click="emit('remove')"><Icon name="trash" /></button>
      <button type="button" :disabled="busy" @click="emit('back')">Back</button>
      <button type="submit" class="primary" :disabled="busy" :aria-busy="busy"><span>{{ entry ? "Save" : "Add" }}</span><span class="spinner" aria-hidden="true" :hidden="!busy"></span></button>
    </div>
  </form>
</template>
