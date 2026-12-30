<script setup lang="ts">
import {computed, inject, ref, watch} from "vue"
import type {Transport} from "../../api/types"
import type {Store} from "../../store/types"
import {StoreKey, TransportKey} from "../../store/types"
import {nextTab} from "../../lib/tabs"
import {useDialogs} from "../../ui/dialogs"
import AppDialog from "../../ui/AppDialog.vue"
import Icon from "../../ui/Icon.vue"
import InfoEmbed from "./InfoEmbed.vue"
import {usageReport} from "./usage-breakdown"
import {buildReport, insightsReport, plainReport, type Report, type ReportKind} from "./report"

// Opened with the report kind as payload: "analytics" (also "details"), "review", "audit" or "board".
const store = inject(StoreKey) as Store
const api = inject(TransportKey) as Transport
const dialogs = useDialogs()
const open = computed(() => dialogs.state.info?.open === true)

const tabs = [["session", "Session"], ["usage", "Usage"], ["insights", "CLI and web"], ["diagnostics", "Diagnostics"]] as const
const keys = tabs.map(([key]) => key as string)
const mounted = ref(false)
const report = ref<Report>({title: "", text: ""})
const analytics = ref(false)
const current = ref("session")
const insights = ref("")
const diagnostics = ref("")
const bar = ref<HTMLElement>()
let request = 0

const texts = computed<Record<string, string>>(() => ({session: report.value.text, insights: insights.value,
  diagnostics: diagnostics.value, usage: open.value && current.value === "usage" ? usageReport(store.state) : ""}))

async function fill(stamp: number, target: typeof insights, load: () => Promise<string>) {
  let text: string
  try {
    text = await load()
  } catch (failure) {
    text = failure instanceof Error ? failure.message : String(failure)
  }
  if (stamp === request && open.value) target.value = text
}

watch(() => dialogs.state.info, (state) => {
  if (!state?.open) return
  const stamp = ++request
  const kind = (state.payload === "details" || !state.payload ? "analytics" : state.payload) as ReportKind
  report.value = buildReport(kind, store.state)
  analytics.value = kind === "analytics"
  current.value = "session"
  mounted.value = true
  if (!analytics.value) return
  insights.value = "Loading local transcript statistics…"
  diagnostics.value = "Checking local components…"
  void fill(stamp, insights, async () => insightsReport(await api.getInsights()))
  void fill(stamp, diagnostics, async () => plainReport(await api.getDiagnostics()))
}, {immediate: true})

function onKeydown(event: KeyboardEvent) {
  const next = nextTab(current.value, keys, event.key)
  if (next === null) return
  event.preventDefault()
  current.value = next
  bar.value?.querySelectorAll<HTMLButtonElement>("[role=tab]")[keys.indexOf(next)]?.focus()
}
function onOpenChange(value: boolean) {
  if (!value) dialogs.close("info")
}
</script>

<template>
  <AppDialog :size="analytics ? 'medium' : 'small'" :id="mounted ? 'info-dialog' : undefined" labelledby="info-title" :open="open" @update:open="onOpenChange" @close="mounted = open">
    <template v-if="mounted">
      <div class="row spread">
        <h2 id="info-title">{{ report.title }}</h2>
        <button type="button" class="icon-button modal-close" data-close="info-dialog" aria-label="Close" title="Close" autofocus @click="dialogs.close('info')"><Icon name="close" /></button>
      </div>
      <p id="info-copy" :hidden="analytics">{{ report.text }}</p>
      <div v-if="analytics" id="info-body">
        <div class="freemodels-segments">
          <div ref="bar" class="freemodels-tabs" role="tablist" aria-label="Analytics" :style="{'--tabs': tabs.length}" @keydown="onKeydown">
            <button v-for="[key, label] in tabs" :key="key" type="button" class="freemodels-tab" role="tab"
              :aria-selected="current === key" :tabindex="current === key ? 0 : -1" @click="current = key">{{ label }}</button>
          </div>
          <InfoEmbed v-for="[key] in tabs" :key="key" class="freemodels-segment" :hidden="current !== key" :text="texts[key]" />
        </div>
      </div>
    </template>
  </AppDialog>
</template>
