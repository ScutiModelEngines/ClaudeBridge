<script setup lang="ts">
import {computed, inject, onMounted, ref} from "vue"
import type {McpConnect, McpPrefill, Transport} from "../api/types"
import {TransportKey} from "../store/types"
import Icon from "../ui/Icon.vue"
import SelectMenu from "../ui/SelectMenu.vue"
import {useMcpMarketplace} from "./useMcpMarketplace"

const emit = defineEmits<{back: []; connected: [result: McpConnect]; prefill: [prefill: McpPrefill]}>()
const api = inject(TransportKey) as Transport
const shelf = useMcpMarketplace(api)
const query = ref("")
const category = ref("")
const categories = computed(() => [{value: "", label: "All categories"},
  ...(shelf.page.value?.categories ?? []).map((each) => ({value: each, label: each}))])
let timer: ReturnType<typeof setTimeout> | undefined

onMounted(() => void shelf.load())

function search() {
  clearTimeout(timer)
  timer = setTimeout(() => void shelf.load(query.value, category.value), 200)
}
function pickCategory(value: string) {
  category.value = value
  void shelf.load(query.value, value)
}
function refresh() {
  void shelf.refresh(query.value, category.value)
}
async function connect(repo: string) {
  const result = await shelf.connect(repo)
  if (!result) return
  if (result.added && result.servers) emit("connected", result)
  else if (result.prefill) emit("prefill", result.prefill)
}
</script>

<template>
  <div class="mcp-market">
    <div class="mcp-market-tools">
      <input v-model="query" type="search" placeholder="Search servers" aria-label="Search servers" autocomplete="off" spellcheck="false" @input="search">
      <SelectMenu label="Category" :options="categories" :value="category" @update:value="pickCategory" />
      <button type="button" class="mcp-refresh" :disabled="shelf.refreshing.value" :aria-busy="shelf.refreshing.value" @click="refresh">
        <span>{{ shelf.refreshing.value ? "Refreshing" : "Refresh catalog" }}</span>
        <span class="spinner" aria-hidden="true" :hidden="!shelf.refreshing.value"></span>
      </button>
    </div>
    <p class="small muted" role="status">
      <template v-if="shelf.page.value">Showing {{ shelf.page.value.servers.length }} of {{ shelf.page.value.total }} servers · Catalog of {{ shelf.page.value.fetched_at.slice(0, 10) }}</template>
      <span v-else-if="shelf.loading.value" class="sr-only">Loading servers…</span>
    </p>
    <ul class="mcp-list mcp-market-list" :aria-busy="shelf.loading.value ? 'true' : 'false'">
      <template v-if="!shelf.page.value">
        <li v-for="n in 6" :key="n" class="mcp-row row spread" aria-hidden="true">
          <div class="mcp-info"><strong class="mcp-name"><span class="skeleton-value" /></strong><p class="small"><span class="skeleton-value" /></p></div>
          <span class="skeleton-value mcp-connect" />
        </li>
      </template>
      <li v-else-if="!shelf.page.value.servers.length" class="small muted">No servers match.</li>
      <li v-for="server in shelf.page.value?.servers ?? []" :key="server.repo" class="mcp-row row spread">
        <div class="mcp-info">
          <strong class="mcp-name">{{ server.name }}</strong>
          <p class="mcp-desc small muted">{{ server.description }}</p>
          <p class="small muted">{{ server.category }}<template v-if="server.flags.length"> · {{ server.flags.join(" ") }}</template></p>
        </div>
        <a class="icon-button" :href="server.url" target="_blank" rel="noopener" :aria-label="`Open ${server.name} on GitHub`" title="Open on GitHub"><Icon name="external" /></a>
        <button type="button" class="primary mcp-connect" :disabled="!!shelf.connecting.value" :aria-busy="shelf.connecting.value === server.repo"
          @click="connect(server.repo)">
          <span>{{ shelf.connecting.value === server.repo ? "Connecting" : "Connect" }}</span>
          <span class="spinner" aria-hidden="true" :hidden="shelf.connecting.value !== server.repo"></span>
        </button>
      </li>
    </ul>
    <div class="dialog-actions">
      <button type="button" @click="emit('back')">Back</button>
    </div>
  </div>
</template>
