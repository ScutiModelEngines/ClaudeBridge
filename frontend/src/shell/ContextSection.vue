<script setup lang="ts">
import {computed, inject, ref, watch} from "vue"
import {StoreKey, type Store} from "../store/types"
import Icon from "../ui/Icon.vue"
import SelectMenu from "../ui/SelectMenu.vue"
import {press} from "../ui/usePress"
import PanelAccordion from "./PanelAccordion.vue"

const THRESHOLDS = [30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95, 100, 0]
const options = THRESHOLDS.map((value) => ({value: String(value), label: value ? `At ${value}%` : "Off"}))
const GROUPS = [["instructions", "instructions", "Instruction files"], ["memory", "memory_files", "Memory files"],
  ["tools", "tools", "Tools and skills"]] as const

const store = inject(StoreKey) as Store
const session = computed(() => store.state.activeId === null ? undefined : store.state.byId[store.state.activeId])
const context = computed(() => session.value?.context)
const hasContext = computed(() => (context.value?.window ?? 0) > 0)
const categories = computed(() => hasContext.value ? context.value!.categories ?? [] : [])
const threshold = computed(() => {
  const value: unknown = session.value?.meta.auto_compact
  return typeof value === "number" ? value : 85
})

function tokenCount(tokens: number, decimals = 1) {
  const kilo = (tokens / 1000).toFixed(decimals)
  return `${decimals ? kilo : Number(kilo)}k`
}
function files(key: string): string[] {
  const value = context.value?.[key]
  return Array.isArray(value) ? value.map(String) : []
}
function compactedText(at: number) {
  const minutes = Math.max(0, Math.floor((Date.now() / 1000 - at) / 60))
  return minutes === 0 ? "Compacted just now" : `Compacted ${minutes} minute${minutes === 1 ? "" : "s"} ago`
}

const problem = ref("")
watch([() => store.state.activeId, threshold], () => { problem.value = "" })
const help = computed(() => problem.value || (threshold.value === 0
  ? "Bridge-triggered compaction off; Claude Code may still compact automatically."
  : `Summarizes older messages at ${threshold.value}% usage.`))

const message = (failure: unknown, fallback: string) => failure instanceof Error && failure.message ? failure.message : fallback

async function setThreshold(value: string) {
  try { await store.actions.setAutoCompact(Number(value)) }
  catch (failure) { problem.value = message(failure, "Unable to save threshold.") }
}

const compactButton = ref<HTMLButtonElement>()
async function compact() {
  const result = await press(compactButton.value!, () => store.actions.add("/compact", [], true),
    {lazy: true, loading: "Compacting", done: "Requested", fail: "Failed"})
  if (result) problem.value = result.ok ? "Compaction requested." : message(result.error, "Unable to compact.")
}
</script>

<template>
  <section class="context-section" id="context" aria-labelledby="context-heading">
    <PanelAccordion section="context" label="Context" summary-id="context-heading" default-open>
      <p class="small muted" data-field="empty" :hidden="hasContext">No data yet</p>
      <div data-field="usage" :hidden="!hasContext">
        <div class="row spread wrap">
          <strong class="context-percent number" data-field="percent">{{ context?.percent }}% used</strong>
          <span v-if="context" class="small muted number" data-field="totals">{{ tokenCount(context.used) }} / {{ tokenCount(context.window, context.window % 1000 ? 1 : 0) }} tokens</span>
        </div>
        <div class="context-meter" role="meter" aria-label="Context used" aria-valuemin="0" aria-valuemax="100"
          :aria-valuenow="Math.max(0, Math.min(100, context?.percent ?? 0))">
          <span v-for="item in categories" :key="item.name" :data-category="item.name.trim().toLowerCase()"
            :style="{'--share': Math.max(0, Math.min(100, item.percent)) + '%'}" />
        </div>
      </div>
      <div class="compact-control">
        <span>Bridge auto-compact</span>
        <SelectMenu label="Bridge auto-compact" aria-describedby="compact-help" :options="options" :value="String(threshold)"
          :disabled="!session" @update:value="setThreshold" />
      </div>
      <p class="small muted" id="compact-help">{{ help }}</p>
      <button ref="compactButton" type="button" class="secondary compact-now" id="compact-now" :disabled="!session"
        @click="compact">Compact now</button>
      <ul class="categories" aria-label="Context breakdown" :hidden="!categories.length">
        <li v-for="item in categories" :key="item.name" class="context-category" :data-category="item.name.trim().toLowerCase()">
          <span class="category-key" aria-hidden="true"></span><span>{{ item.name }}</span><span class="number">{{ tokenCount(item.tokens) }}</span><span class="number muted">{{ item.percent.toFixed(1) }}%</span>
        </li>
      </ul>
      <!-- Keyed by session, so a group opened in one chat starts folded in the next. -->
      <details v-for="[field, key, title] in GROUPS" :key="field + store.state.activeId" class="category-group"
        :data-field="field" :hidden="!files(key).length">
        <summary>{{ title }} <span class="muted">{{ files(key).length ? "· " + files(key).length : "" }}</span></summary>
        <ul><li v-for="(item, index) in files(key)" :key="index">{{ item }}</li></ul>
      </details>
      <p class="row small muted compacted" :hidden="!Number.isFinite(context?.compacted_at)">
        <Icon name="clock" />
        <span data-field="compacted">{{ context?.compacted_at != null ? compactedText(context.compacted_at) : "" }}</span>
      </p>
    </PanelAccordion>
  </section>
</template>
