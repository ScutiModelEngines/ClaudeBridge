<script setup lang="ts">
import {computed, inject, onMounted, ref} from "vue"
import type {Transport} from "../api/types"
import {TransportKey} from "../store/types"
import {copyText} from "../ui/clipboard"
import Icon from "../ui/Icon.vue"
import SelectMenu from "../ui/SelectMenu.vue"
import {press} from "../ui/usePress"
import {useApiMarketplace} from "./useApiMarketplace"

const emit = defineEmits<{back: []}>()
const api = inject(TransportKey) as Transport
const shelf = useApiMarketplace(api)
const query = ref("")
const category = ref("")
const auth = ref("")
const categories = computed(() => [{value: "", label: "All categories"},
  ...(shelf.page.value?.categories ?? []).map((each) => ({value: each, label: each}))])
const auths = computed(() => [{value: "", label: "Any auth"},
  ...(shelf.page.value?.auths ?? []).map((each) => ({value: each, label: each === "No" ? "No key" : each}))])
let timer: ReturnType<typeof setTimeout> | undefined

onMounted(() => void shelf.load())

function reload() {
  void shelf.load(query.value, category.value, auth.value)
}
function search() {
  clearTimeout(timer)
  timer = setTimeout(reload, 200)
}
function pickCategory(value: string) {
  category.value = value
  reload()
}
function pickAuth(value: string) {
  auth.value = value
  reload()
}
function refresh() {
  void shelf.refresh(query.value, category.value, auth.value)
}
function copy(event: Event, url: string) {
  press(event.currentTarget as HTMLButtonElement, () => copyText(url), {tip: "Copied", failTip: "Copy failed"})
}
</script>

<template>
  <div class="mcp-market">
    <div class="mcp-market-tools">
      <input v-model="query" type="search" placeholder="Search APIs" aria-label="Search APIs" autocomplete="off" spellcheck="false" @input="search">
      <SelectMenu label="Category" :options="categories" :value="category" @update:value="pickCategory" />
      <SelectMenu label="Auth" :options="auths" :value="auth" @update:value="pickAuth" />
      <button type="button" class="mcp-refresh" :disabled="shelf.refreshing.value" :aria-busy="shelf.refreshing.value" @click="refresh">
        <span>{{ shelf.refreshing.value ? "Refreshing" : "Refresh catalog" }}</span>
        <span class="spinner" aria-hidden="true" :hidden="!shelf.refreshing.value"></span>
      </button>
    </div>
    <p class="small muted" role="status">
      <template v-if="shelf.page.value">Showing {{ shelf.page.value.apis.length }} of {{ shelf.page.value.total }} APIs · Catalog of {{ shelf.page.value.fetched_at.slice(0, 10) }}</template>
      <span v-else-if="shelf.loading.value" class="sr-only">Loading APIs…</span>
    </p>
    <ul class="mcp-list mcp-market-list" :aria-busy="shelf.loading.value ? 'true' : 'false'">
      <template v-if="!shelf.page.value">
        <li v-for="n in 6" :key="n" class="mcp-row row spread" aria-hidden="true">
          <div class="mcp-info"><strong class="mcp-name"><span class="skeleton-value" /></strong><p class="small"><span class="skeleton-value" /></p></div>
          <span class="skeleton-value mcp-connect" />
        </li>
      </template>
      <li v-else-if="!shelf.page.value.apis.length" class="small muted">No APIs match.</li>
      <li v-for="entry in shelf.page.value?.apis ?? []" :key="entry.url + entry.name" class="mcp-row row spread">
        <div class="mcp-info">
          <strong class="mcp-name">{{ entry.name }}</strong>
          <p class="mcp-desc small muted">{{ entry.description }}</p>
          <p class="small muted">{{ entry.category }} · {{ entry.auth === "No" ? "No key" : entry.auth }} · HTTPS {{ entry.https }} · CORS {{ entry.cors }}</p>
        </div>
        <button type="button" class="icon-button" :aria-label="`Copy ${entry.name} link`" title="Copy link" @click="copy($event, entry.url)"><Icon name="copy" /></button>
        <a class="icon-button" :href="entry.url" target="_blank" rel="noopener" :aria-label="`Open ${entry.name} docs`" title="Open docs"><Icon name="external" /></a>
      </li>
    </ul>
    <div class="dialog-actions">
      <button type="button" @click="emit('back')">Back</button>
    </div>
  </div>
</template>
