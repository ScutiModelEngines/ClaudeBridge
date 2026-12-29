<script setup lang="ts">
import {computed, inject, reactive, ref, watch} from "vue"
import type {McpConnect, McpFields, McpPrefill, McpServer, Transport} from "../api/types"
import {TransportKey} from "../store/types"
import {askConfirm, useDialogs} from "../ui/dialogs"
import AppDialog from "../ui/AppDialog.vue"
import Icon from "../ui/Icon.vue"
import {toast, toastError} from "../ui/toasts"
import {useMcpHealth} from "../app/mcp-health"
import ApiMarketplace from "./ApiMarketplace.vue"
import McpMarketplace from "./McpMarketplace.vue"
import McpServerForm from "./McpServerForm.vue"
import McpServerRow from "./McpServerRow.vue"

const CACHE_KEY = "ccb.mcp.servers.2"

const api = inject(TransportKey) as Transport
const health = useMcpHealth(api)
const dialogs = useDialogs()
const open = computed(() => dialogs.state.mcp?.open === true)

const rows = ref<McpServer[] | null>(null)
const status = ref("")
const savingIds = reactive(new Set<string>())
const openIds = reactive(new Set<string>())
const view = ref<"list" | "add" | "edit" | "marketplace" | "apis">("list")
const editedId = ref("")
const prefill = ref<McpPrefill | null>(null)
const edited = computed(() => rows.value?.find((each) => each.id === editedId.value))
const heading = computed(() => view.value === "marketplace" ? "MCP marketplace" : view.value === "apis" ? "API marketplace" : view.value === "add" ? "Add an MCP server" : view.value === "edit" ? editedId.value : "MCP servers")
const saving = ref(false)
const sections = computed(() => [
  {title: "Your servers", count: 1, servers: rows.value?.filter((each) => each.group !== "built-in")},
  {title: "Built in", count: 8, servers: rows.value?.filter((each) => each.group === "built-in")},
])

// Last server list seen, kept across visits so the modal opens at once and the fresh list fills in behind it.
function readCache(): McpServer[] | null {
  try {
    const servers = JSON.parse(localStorage.getItem(CACHE_KEY) ?? "null")
    return Array.isArray(servers) ? servers as McpServer[] : null
  } catch {
    return null
  }
}
function writeCache(servers: McpServer[]) {
  try { localStorage.setItem(CACHE_KEY, JSON.stringify(servers)) } catch { /* storage full or blocked: the cache is optional */ }
}

let cached = readCache()
let rendered = ""
let saves = 0
let opening = 0

// Replace the rows only when the list changed; open accordions stay open through openIds.
function paint(servers: McpServer[]) {
  const json = JSON.stringify(servers)
  if (json === rendered) return
  rendered = json
  rows.value = servers
  health.sync(servers)
}

async function show() {
  const version = ++opening
  view.value = "list"
  prefill.value = null
  status.value = ""
  if (cached) paint(cached)
  else {
    rows.value = null
    rendered = ""
  }
  try {
    const {servers} = await api.listMcp()
    cached = servers
    writeCache(servers)
    // A switch being saved owns its row: its own answer updates it.
    if (version === opening && !saves) paint(servers)
  } catch (failure) {
    if (version === opening) {
      if (cached) {
        return toast("warning", "Could not refresh the MCP servers; showing the last saved list.")
      }
      rows.value = []
      status.value = "Could not load. Close this window and open it again."
      return toastError(failure)
    }
  }
  if (version === opening) status.value = ""
}

// The switch stays focusable while it saves; a second press is undone.
async function onSwitch(server: McpServer, event: Event) {
  const input = event.target as HTMLInputElement
  const enabled = input.checked
  if (savingIds.has(server.id)) {
    input.checked = !enabled
    return
  }
  savingIds.add(server.id)
  saves++
  try {
    const {servers} = await api.setMcp(server.id, enabled)
    cached = servers
    writeCache(servers)
    rendered = JSON.stringify(servers)
    const saved = servers.find((each) => each.id === server.id)
    if (saved) {
      const row = rows.value?.find((each) => each.id === server.id)
      if (row) {
        row.enabled = saved.enabled
        row.problem = saved.problem
      }
      health.sync(servers)
      input.checked = saved.enabled
    }
  } catch (failure) {
    input.checked = !enabled
    toastError(failure)
  } finally {
    savingIds.delete(server.id)
    saves--
  }
}

function keep(servers: McpServer[]) {
  cached = servers
  writeCache(servers)
  paint(servers)
  health.sync(servers)
}
function edit(server: McpServer) {
  editedId.value = server.id
  prefill.value = null
  view.value = "edit"
}
function onConnected(result: McpConnect) {
  keep(result.servers ?? [])
  view.value = "list"
}
function onPrefill(proposal: McpPrefill) {
  prefill.value = proposal
  view.value = "add"
}
async function submit(name: string, fields: McpFields) {
  saving.value = true
  try {
    keep((await (view.value === "edit" ? api.changeMcp(name, fields) : api.addMcp(name, fields))).servers)
    prefill.value = null
    view.value = "list"
  } catch (failure) {
    toastError(failure)
  } finally {
    saving.value = false
  }
}
async function confirmRemove() {
  const id = editedId.value
  if (await askConfirm({title: `Remove ${id}?`, text: "New sessions no longer get this server, and its saved values are deleted. The program itself stays on your computer.",
    label: "Remove", run: async () => { keep((await api.removeMcp(id)).servers) }})) view.value = "list"
}

function onDetails(id: string, event: Event) {
  const details = event.target as HTMLDetailsElement
  if (details.open) openIds.add(id)
  else openIds.delete(id)
}

// Each open() makes a new state object, so opening the shown dialog again reloads it.
watch(() => dialogs.state.mcp, (state) => {
  if (state?.open) void show()
}, {immediate: true})

function onOpenChange(value: boolean) {
  if (!value) dialogs.close("mcp")
}
function closeDialog() {
  dialogs.close("mcp")
}
</script>

<template>
  <AppDialog id="mcp-page" size="medium" label="MCP servers" :open="open" @update:open="onOpenChange">
    <div class="mcp-head row spread">
      <h2>{{ heading }}</h2>
      <button type="button" class="icon-button modal-close" aria-label="Close" title="Close" autofocus @click="closeDialog">
        <Icon name="close" />
      </button>
    </div>
    <template v-if="view === 'list'">
      <p class="mcp-note small muted">Your servers work in every session except over SSH. The built-in ones go through FreeRouter: speech, images and video in every session, the others in FreeRouter sessions. Changes apply to new sessions.</p>
      <p class="small muted" role="status">{{ status }}<span v-if="!rows" class="sr-only">Loading servers…</span></p>
      <div class="mcp-list">
        <section v-for="section in sections" :key="section.title" :aria-label="section.title">
          <div class="mcp-section-head row spread">
            <h3>{{ section.title }}</h3>
            <div v-if="section.title === 'Your servers'" class="mcp-section-actions">
              <button type="button" :disabled="!rows" @click="view = 'marketplace'">Marketplace</button>
              <button type="button" :disabled="!rows" @click="view = 'apis'">API Marketplace</button>
              <button type="button" class="primary" :disabled="!rows" @click="prefill = null; view = 'add'">Add server</button>
            </div>
          </div>
          <ul class="mcp-grid">
            <template v-if="!section.servers">
              <li v-for="n in section.count" :key="n" class="mcp-row row spread" aria-hidden="true">
                <div class="mcp-info"><strong class="mcp-name"><span class="skeleton-value" /></strong><p class="small"><span class="skeleton-value" /></p></div>
                <span class="mcp-switch"><span class="mcp-switch-thumb"></span></span>
              </li>
            </template>
            <li v-if="section.servers && !section.servers.length" class="small muted">No servers yet.</li>
            <McpServerRow v-for="server in section.servers ?? []" :key="server.id" :server="server" :saving="savingIds.has(server.id)"
              :details-open="openIds.has(server.id)" :health="health.row(server.id)"
              @toggle="onSwitch(server, $event)" @details="onDetails(server.id, $event)" @edit="edit(server)"
              @check="health.check(server.id)" />
          </ul>
        </section>
      </div>
    </template>
    <McpMarketplace v-else-if="view === 'marketplace'" @back="view = 'list'" @connected="onConnected" @prefill="onPrefill" />
    <ApiMarketplace v-else-if="view === 'apis'" @back="view = 'list'" />
    <div v-else class="mcp-edit">
      <McpServerForm :key="view + editedId + (prefill?.repo ?? '')" :entry="view === 'edit' ? edited : undefined"
        :prefill="view === 'add' ? prefill : null" :busy="saving"
        @save="submit" @back="view = 'list'" @remove="confirmRemove" />
    </div>
  </AppDialog>
</template>
