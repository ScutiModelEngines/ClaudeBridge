<script setup lang="ts">
import {computed, inject, nextTick, onMounted, onUnmounted, ref, watch} from "vue"
import {FakeKey, StoreKey} from "../store/types"
import {folderName} from "./layout"
import AppDialog from "../ui/AppDialog.vue"
import Icon from "../ui/Icon.vue"
import {
  createFakeSearch, createSearchStore, excerptOf, excerptParts, hitStamp, liveSearch,
  type SearchResult, type SearchStore
} from "./chat-search"

const emit = defineEmits<{navigate: [target: {conversationId: string; messageId: string}]}>()

const store = inject(StoreKey)!
const fake = inject(FakeKey, false)
const search: SearchStore = createSearchStore(fake ? createFakeSearch() : liveSearch)
const {state} = search
const input = ref<HTMLInputElement>()

// The dialog opens on the global-search window event, keeps its query between opens, and closes with the Escape key.
function open() {
  search.setOpen(true)
  nextTick(() => { input.value?.focus(); input.value?.select() })
}
function close() {
  search.setOpen(false)
  nextTick(() => document.getElementById("global-search-button")?.focus())
}
function onOpenChange(value: boolean) {
  if (!value) search.setOpen(false)
}
const globalSearch = () => open()
onMounted(() => window.addEventListener("bridge:global-search", globalSearch))
onUnmounted(() => window.removeEventListener("bridge:global-search", globalSearch))
defineExpose({open, close})

const folderOptions = computed(() => {
  const folders = new Set<string>()
  for (const row of state.results) if (row.cwd) folders.add(row.cwd)
  for (const session of store.state.sessions) if (session.cwd) folders.add(session.cwd)
  return [...folders].sort((a, b) => a.localeCompare(b))
})
const providerOptions = computed(() => {
  const ids = new Set<string>()
  for (const row of state.results) if (row.provider) ids.add(row.provider)
  for (const row of store.state.providers) if (row.id) ids.add(row.id)
  return [...ids].sort()
})
const providerLabel = (id: string) => store.state.providers.find((row) => row.id === id)?.label || id
const folders = computed(() => [{label: "Any folder", value: ""}, ...folderOptions.value.map((cwd) => ({label: folderName(cwd), value: cwd}))])
const providers = computed(() => [{label: "Any provider", value: ""}, ...providerOptions.value.map((id) => ({label: providerLabel(id), value: id}))])
const filtered = computed(() => Boolean(state.filters.folder || state.filters.provider))

const status = computed(() => {
  if (!state.query.trim()) return ""
  if (state.loading) return "Searching…"
  if (state.error) return state.error
  if (!state.results.length) return "No matches."
  return `${state.total} ${state.total === 1 ? "chat" : "chats"}`
})

function onQuery(event: Event) {
  if ((event as InputEvent).isComposing) return
  search.setQuery((event.target as HTMLInputElement).value)
}
function onCompositionEnd(event: Event) {
  search.setQuery((event.target as HTMLInputElement).value)
}
function setFolder(event: Event) {
  search.setFilter("folder", (event.target as HTMLSelectElement).value)
}
function setProvider(event: Event) {
  search.setFilter("provider", (event.target as HTMLSelectElement).value)
}
function clearFilters() {
  search.clearFilters()
}
function choose(result: SearchResult, hitIndex = 0) {
  emit("navigate", search.target(result, result.hits[hitIndex]))
  search.setOpen(false)
}
function onRowKey(event: KeyboardEvent, result: SearchResult) {
  if (event.isComposing) return
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault()
    choose(result)
  }
}
watch(() => state.open, (openNow) => {
  if (openNow) nextTick(() => { input.value?.focus(); input.value?.select() })
})
</script>

<template>
  <AppDialog :open="state.open" size="large" labelledby="global-search-title" @update:open="onOpenChange" @close="close">
    <div class="row spread">
      <h2 id="global-search-title">Search chats</h2>
      <button type="button" class="icon-button modal-close" aria-label="Close" title="Close" @click="close"><Icon name="close" /></button>
    </div>
    <div class="global-search-field">
      <Icon name="search" />
      <input ref="input" type="search" id="global-search-query" aria-label="Search chats" autocomplete="off"
        placeholder="Search titles and messages" :value="state.query" @input="onQuery" @compositionend="onCompositionEnd" />
    </div>
    <div class="global-search-filters row wrap">
      <label class="global-search-filter">
        <span class="small muted">Folder</span>
        <select :value="state.filters.folder" aria-label="Filter by folder" @change="setFolder">
          <option v-for="option in folders" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
      </label>
      <label class="global-search-filter">
        <span class="small muted">Provider</span>
        <select :value="state.filters.provider" aria-label="Filter by provider" @change="setProvider">
          <option v-for="option in providers" :key="option.value" :value="option.value">{{ option.label }}</option>
        </select>
      </label>
      <button v-if="filtered" type="button" class="secondary" @click="clearFilters">Clear filters</button>
    </div>
    <p class="small muted global-search-status" role="status" aria-live="polite">{{ status }}</p>
    <div ref="list" class="global-search-results" role="list" aria-label="Search results">
      <p v-if="!state.query.trim()" class="muted global-search-hint">Type a word or phrase to find it in open and saved chats.</p>
      <p v-else-if="state.loading" class="muted global-search-hint">Searching…</p>
      <p v-else-if="state.error" class="global-search-error" role="alert">{{ state.error }}</p>
      <p v-else-if="!state.results.length" class="muted global-search-hint">No matches for “{{ state.query.trim() }}”.</p>
      <article v-for="result in state.results" v-else :key="result.id" class="global-search-result" role="listitem"
        tabindex="0" @click="choose(result)" @keydown="onRowKey($event, result)">
        <header class="global-search-head">
          <h3>{{ result.title || result.id }}</h3>
          <span v-if="result.match !== 'text'" class="small muted">Title match</span>
          <span v-if="result.partial" class="small global-search-partial" title="Only part of this chat was searched">Partial</span>
        </header>
        <p class="small muted global-search-meta">
          {{ folderName(result.cwd) }}<span v-if="result.provider"> · {{ providerLabel(result.provider) }}</span>
        </p>
        <p v-if="result.error" class="small global-search-error">{{ result.error }}</p>
        <ol class="global-search-hits">
          <li v-for="(hit, index) in result.hits" :key="hit.message_id + index">
            <button type="button" class="global-search-hit" @click.stop="choose(result, index)">
              <span class="global-search-hit-top">
                <span class="small muted">{{ hit.role === "user" ? "You" : "ClaudeBridge" }}</span>
                <time v-if="hitStamp(hit.at)" class="small muted">{{ hitStamp(hit.at) }}</time>
              </span>
              <span class="global-search-excerpt">
                <template v-for="(part, at) in excerptParts(excerptOf(hit.text, state.query), state.query)" :key="at">
                  <mark v-if="part.match">{{ part.text }}</mark><template v-else>{{ part.text }}</template>
                </template>
              </span>
            </button>
          </li>
        </ol>
      </article>
    </div>
    <button v-if="state.next !== null && !state.loading" type="button" class="secondary global-search-more"
      :disabled="state.paging" :aria-busy="state.paging" @click="search.more()">
      <span v-if="state.paging" class="spinner" aria-hidden="true" /><template v-else>Show more</template>
    </button>
  </AppDialog>
</template>

<style scoped>
.global-search-field { display: flex; align-items: center; gap: 8px; margin-top: 12px; }
.global-search-field input { flex: 1; min-width: 0; padding: 8px 12px; }
.global-search-filters { margin-top: 10px; gap: 10px; align-items: flex-end; }
.global-search-filter { display: grid; gap: 3px; min-width: 0; }
.global-search-filter select { max-width: 100%; }
.global-search-status { margin-top: 10px; min-height: 1.5em; }
.global-search-results { flex: 1; min-height: 0; overflow: auto; scrollbar-gutter: stable; margin-top: 4px; padding: 5px; margin-inline: -5px; display: grid; gap: 8px; align-content: start; }
.global-search-hint, .global-search-error { overflow-wrap: anywhere; }
.global-search-skeleton { display: grid; gap: 10px; }
.global-search-result { border: 1px solid var(--line); border-radius: var(--radius); padding: 10px 12px; cursor: pointer; }
.global-search-result:hover { background: var(--hover); }
.global-search-head { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
.global-search-head h3 { font-size: 14px; overflow-wrap: anywhere; }
.global-search-partial { color: var(--warn); }
.global-search-meta { margin-top: 2px; overflow-wrap: anywhere; }
.global-search-hits { list-style: none; margin: 6px 0 0; padding: 0; display: grid; gap: 2px; }
.global-search-hit { display: grid; gap: 2px; width: 100%; text-align: left; padding: 6px 8px; overflow-wrap: anywhere; }
.global-search-hit-top { display: flex; gap: 8px; align-items: baseline; }
.global-search-excerpt { display: block; }
.global-search-excerpt mark { background: var(--accent-soft); color: var(--text); border-radius: 3px; padding: 0 1px; }
.global-search-more { margin-top: 10px; align-self: flex-start; }
</style>
