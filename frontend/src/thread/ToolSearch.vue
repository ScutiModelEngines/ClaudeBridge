<script setup lang="ts">
import {computed, nextTick, onUnmounted, ref} from "vue"
import Icon from "../ui/Icon.vue"
import {searchToolIndex, toolIndex} from "./tool-history"
import type {TurnNode} from "./turns"

const props = defineProps<{turns: readonly TurnNode[]}>()
const emit = defineEmits<{toggle: [open: boolean, restoreFocus: boolean]; jump: [turnKey: string, cardKey: string]}>()

const form = ref<HTMLFormElement>()
const input = ref<HTMLInputElement>()
const query = ref("")
const applied = ref("")
const shown = ref(false)
let open = false
let fade = 0

const index = computed(() => toolIndex(props.turns))
const result = computed(() => searchToolIndex(index.value, applied.value))

function typed(event: Event) {
  if (!(event as InputEvent).isComposing) applied.value = query.value
}

function close(restoreFocus = false) {
  query.value = ""
  applied.value = ""
  if (!open) return
  open = false
  emit("toggle", false, restoreFocus)
  const element = form.value
  if (!element) return
  const token = ++fade
  element.getAnimations().forEach((animation) => animation.cancel())
  element.animate(
    [{opacity: 1, transform: "none"}, {opacity: 0, transform: "translateY(-8px)"}],
    {duration: 150, easing: "ease-in", fill: "forwards"}
  ).finished.then(() => { if (token === fade) shown.value = false }, () => {})
}

async function toggle() {
  if (open) { close(true); return }
  open = true
  fade++
  query.value = ""
  applied.value = ""
  form.value?.getAnimations().forEach((animation) => animation.cancel())
  shown.value = true
  emit("toggle", true, false)
  await nextTick()
  form.value?.animate(
    [{opacity: 0, transform: "translateY(-8px)"}, {opacity: 1, transform: "none"}],
    {duration: 160, easing: "ease-out"}
  )
  input.value?.focus()
}

function keydown(event: KeyboardEvent) {
  if (event.isComposing) return
  if (event.key === "Escape") {
    event.preventDefault()
    event.stopPropagation()
    close(true)
  }
}

function jump(turnKey: string, cardKey: string) {
  emit("jump", turnKey, cardKey)
}

onUnmounted(() => { fade++ })

defineExpose({toggle, close})
</script>

<template>
  <form ref="form" id="tool-search" class="tool-search" role="search" aria-label="Search tool calls"
    :hidden="!shown" @submit.prevent @keydown="keydown">
    <div class="tool-search-head row">
      <Icon name="search" />
      <input ref="input" v-model="query" type="search" id="tool-query" aria-label="Search tool calls by name, status or file path"
        autocomplete="off" placeholder="Search tools by name, status or file path" @input="typed" @compositionend="typed" />
      <button type="button" class="icon-button" id="tool-search-close" aria-label="Close tool search" title="Close tool search"
        @click="close(true)"><Icon name="close" /></button>
    </div>
    <p v-if="index.partial" class="tool-search-partial small" role="status">
      Partial coverage: {{ index.missing }} earlier tool {{ index.missing === 1 ? "call has" : "calls have" }} no saved record,
      so {{ index.missing === 1 ? "its" : "their" }} status and file path are unknown.
    </p>
    <div class="tool-search-results" id="tool-search-results">
      <p v-if="!index.total" class="tool-search-empty small muted">No tool calls in this chat yet.</p>
      <p v-else-if="!result.total" class="tool-search-empty small muted" role="status">No tool calls match “{{ applied.trim() }}”.</p>
      <p v-else class="tool-search-count small muted" role="status">{{ result.total }} of {{ index.total }} tool {{ index.total === 1 ? "call" : "calls" }}</p>
      <section v-for="group in result.groups" :key="group.turnKey" class="tool-search-turn" :aria-label="group.title">
        <h3 class="tool-search-turn-title">{{ group.title }}</h3>
        <ul class="tool-search-entries">
          <li v-for="entry in group.entries" :key="entry.id">
            <button type="button" class="tool-search-entry" :title="entry.path || entry.name" @click="jump(entry.turnKey, entry.cardKey)">
              <span class="tool-search-name">{{ entry.label }}</span>
              <span class="tool-search-status" :data-status="entry.status.toLowerCase()">{{ entry.status }}</span>
              <span v-if="entry.path" class="tool-search-path mono">{{ entry.path }}</span>
              <span v-if="entry.repeat > 1" class="tool-search-repeat mono">×{{ entry.repeat }}</span>
            </button>
          </li>
        </ul>
      </section>
    </div>
  </form>
</template>

<style scoped>
.tool-search {
  position: absolute; z-index: 3; top: calc(var(--chat-head) + 8px); right: calc(var(--side) + var(--sb)); left: var(--side);
  max-width: 640px; margin-inline-start: auto; padding: 8px;
  display: flex; flex-direction: column; gap: 8px;
  border: 1px solid var(--line); border-radius: var(--radius); background: var(--panel); box-shadow: 0 8px 24px #0008;
}
.tool-search-head { gap: 6px; }
.tool-search-head > .icon { color: var(--muted); }
.tool-search-head input { flex: 1 1 auto; min-width: 0; }
.tool-search-partial { padding: 6px 8px; color: var(--warn); background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius); }
.tool-search-results { display: flex; flex-direction: column; gap: 8px; max-height: min(46vh, 420px); overflow: auto; scrollbar-gutter: stable; padding-inline-end: 2px; }
.tool-search-turn { display: grid; gap: 4px; }
.tool-search-turn + .tool-search-turn { padding-block-start: 8px; border-block-start: 1px solid var(--line); }
.tool-search-turn-title { margin: 0; padding-inline: 4px; font-size: 12px; font-weight: 600; color: var(--muted); overflow-wrap: anywhere; }
.tool-search-entries { list-style: none; margin: 0; padding: 0; display: grid; gap: 2px; }
.tool-search-entry { width: 100%; display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; padding: 6px 8px; text-align: left; }
.tool-search-entry:is(:hover, [data-lit]):not(:disabled) { background: var(--hover); }
.tool-search-name { font-weight: 600; color: var(--text); }
.tool-search-status { font-size: 12px; color: var(--muted); }
.tool-search-status[data-status=complete] { color: var(--positive); }
.tool-search-status[data-status=failed] { color: var(--error); }
.tool-search-status[data-status=running] { color: var(--accent); }
.tool-search-status[data-status=unknown] { color: var(--warn); }
.tool-search-path { min-width: 0; font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
.tool-search-repeat { font-size: 12px; color: var(--muted); }
.tool-search-empty, .tool-search-count { padding-inline: 4px; }
@media (max-width: 699px) {
  .tool-search { left: var(--side); right: var(--side); max-width: none; }
  .tool-search-head input { font-size: 16px; min-height: 44px; }
  .tool-search-entry { min-height: 44px; }
}
</style>
