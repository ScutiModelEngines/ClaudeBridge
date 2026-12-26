<script setup lang="ts">
import {computed, inject, reactive, ref, watch} from "vue"
import type {McpServer, Transport} from "../api/types"
import {TransportKey} from "../store/types"
import {useDialogs} from "../ui/dialogs"
import AppDialog from "../ui/AppDialog.vue"
import Icon from "../ui/Icon.vue"
import {toast, toastError} from "../ui/toasts"

const CACHE_KEY = "ccb.mcp.servers"

const api = inject(TransportKey) as Transport
const dialogs = useDialogs()
const open = computed(() => dialogs.state.mcp?.open === true)

const rows = ref<McpServer[] | null>(null)
const status = ref("")
const savingIds = reactive(new Set<string>())
const openIds = reactive(new Set<string>())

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
}

async function show() {
  const version = ++opening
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
      <h2>MCP servers</h2>
      <button type="button" class="icon-button modal-close" aria-label="Close" title="Close" autofocus @click="closeDialog">
        <Icon name="close" />
      </button>
    </div>
    <p class="mcp-note small muted">Speech, images and video work in every session, the others in FreeRouter sessions. All go through FreeRouter. Changes apply to new sessions.</p>
    <p class="small muted" role="status">{{ status }}<span v-if="!rows" class="sr-only">Loading servers…</span></p>
    <ul class="mcp-list">
      <template v-if="!rows">
        <li v-for="n in 4" :key="n" class="mcp-row row spread" aria-hidden="true">
          <div class="mcp-info"><strong class="mcp-name"><span class="skeleton-value" /></strong><p class="small"><span class="skeleton-value" /></p></div>
          <span class="mcp-switch"><span class="mcp-switch-thumb"></span></span>
        </li>
      </template>
      <li v-for="server in rows ?? []" :key="server.id" class="mcp-row row spread" :data-id="server.id">
        <div class="mcp-info">
          <strong class="mcp-name">{{ server.name }}</strong>
          <p class="mcp-desc small muted">{{ server.description }}</p>
          <p class="mcp-problem small error" :hidden="!server.problem">{{ server.problem ?? "" }}</p>
          <p v-if="server.timeout_ms" class="small muted">Execution timeout: {{ server.timeout_ms / 1000 }}s</p>
          <details v-if="server.descriptors?.length" class="small muted"
            :open="openIds.has(server.id)" @toggle="onDetails(server.id, $event)">
            <summary>Estimated descriptor tokens: {{ server.descriptor_tokens }}</summary>
            <ul>
              <li v-for="tool in server.descriptors" :key="tool.name">{{ tool.name }}: ~{{ tool.estimated_tokens }} tokens{{ tool.large ? " (large — review if unused)" : "" }}</li>
            </ul>
          </details>
        </div>
        <label class="mcp-switch">
          <input type="checkbox" role="switch" :checked="server.enabled" :aria-label="`Enable ${server.name}`"
            :aria-busy="savingIds.has(server.id) ? 'true' : 'false'" @change="onSwitch(server, $event)">
          <span class="mcp-switch-thumb"></span>
          <span class="spinner" aria-hidden="true" :hidden="!savingIds.has(server.id)"></span>
        </label>
      </li>
    </ul>
  </AppDialog>
</template>
