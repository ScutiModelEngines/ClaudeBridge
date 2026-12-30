<script setup lang="ts">
import {computed, inject, onMounted, onUnmounted, ref, watch} from "vue"
import type {HandoffDraft, HandoffResult, HandoffSection, ProviderRow} from "../api/types"
import type {Store} from "../store/types"
import {StoreKey, TransportKey} from "../store/types"
import AppDialog from "../ui/AppDialog.vue"
import Icon from "../ui/Icon.vue"
import {toastError} from "../ui/toasts"

// Session handoff (feature 16). Opened with the window event "bridge:handoff" (see shell/workspace-actions.ts).
// Self-contained: injects the store and transport, reads the active chat's visible records through getHandoff,
// previews the exact outgoing text, and sends only confirmed text to a new linked session. A failed launch
// keeps the draft and the original session.

const SECTION_LABELS: Record<HandoffSection, string> = {
  goal: "Goal", decisions: "Decisions", completed: "Completed work", changed_paths: "Changed paths",
  failed_checks: "Failed checks", next_action: "Next action",
}
const SECTION_ORDER: HandoffSection[] = ["goal", "decisions", "completed", "changed_paths", "failed_checks", "next_action"]

const store = inject(StoreKey) as Store
const api = inject(TransportKey)!

const open = ref(false)
const draft = ref<HandoffDraft | null>(null)
const loading = ref(false)
const busy = ref(false)
const launched = ref<HandoffResult | null>(null)
const included = ref<Record<HandoffSection, boolean>>(blankIncluded())
const edited = ref<Record<HandoffSection, string>>(blankText())
const provider = ref("")
const model = ref("")
const effort = ref("medium")
const cwd = ref("")
const title = ref("")
const providers = ref<ProviderRow[]>([])
let operationId = ""

function blankIncluded(): Record<HandoffSection, boolean> {
  return {goal: true, decisions: false, completed: true, changed_paths: true, failed_checks: true, next_action: true}
}
function blankText(): Record<HandoffSection, string> {
  return {goal: "", decisions: "", completed: "", changed_paths: "", failed_checks: "", next_action: ""}
}

const providerModels = computed(() => providers.value.find((row) => row.id === provider.value))
const modelChoices = computed(() => {
  const row = providerModels.value
  if (!row) return [] as {id: string; label: string}[]
  return (row.models ?? []).map((id) => ({id, label: row.model_labels?.[id] ?? id}))
})
// The exact outgoing text: headings and the included, edited bodies, in order.
const outgoing = computed(() => {
  const lines = ["# Session handoff: " + (draft.value?.title ?? ""), ""]
  for (const section of SECTION_ORDER) {
    if (!included.value[section]) continue
    const body = edited.value[section].trim()
    if (!body) continue
    lines.push("## " + SECTION_LABELS[section], "", body, "")
  }
  return lines.join("\n").trimEnd() + "\n"
})
const disabled = computed(() => busy.value || loading.value || !outgoing.value.trim()
  || !provider.value || !model.value || !cwd.value.trim())

async function load() {
  launched.value = null
  operationId = ""
  const id = store.state.activeId
  if (!id) return
  loading.value = true
  try {
    const [next, list] = await Promise.all([
      api.getHandoff(id),
      api.listProviders().catch(() => [] as ProviderRow[])
    ])
    if (!open.value || id !== store.state.activeId) return
    draft.value = next
    providers.value = list
    included.value = Object.fromEntries(SECTION_ORDER.map((name) => [name,
      next.default_sections.includes(name) || Boolean(next.sections[name]?.trim())])) as Record<HandoffSection, boolean>
    edited.value = {goal: next.sections.goal ?? "", decisions: next.sections.decisions ?? "",
      completed: next.sections.completed ?? "", changed_paths: next.sections.changed_paths ?? "",
      failed_checks: next.sections.failed_checks ?? "", next_action: next.sections.next_action ?? ""}
    provider.value = next.provider
    model.value = next.model
    effort.value = next.effort
    cwd.value = next.cwd
    title.value = "Handoff of " + next.title
  } catch (failure) {
    toastError(failure)
  } finally {
    loading.value = false
  }
}

// A different provider may not offer the current model: pick its first when the current one is gone.
watch(provider, () => {
  const choices = modelChoices.value
  if (choices.length && !choices.some((choice) => choice.id === model.value)) model.value = choices[0].id
})

function onWindowOpen() {
  open.value = true
  void load()
}
function close() {
  open.value = false
  launched.value = null
}
function onOpenChange(value: boolean) {
  if (!value) close()
}

async function confirm() {
  if (disabled.value || busy.value || !draft.value) return
  busy.value = true
  // One operation ID for this confirmation: a retry after a failed launch reuses it, so the server
  // creates at most one destination even if the first request reached it.
  operationId ||= (crypto.randomUUID?.() ?? String(Date.now())) + ""
  try {
    const result = await api.launchHandoff(store.state.activeId!, {
      operation_id: operationId,
      text: outgoing.value,
      sections: SECTION_ORDER.filter((section) => included.value[section]),
      provider: provider.value, model: model.value, effort: effort.value,
      cwd: cwd.value.trim(), title: title.value.trim() || undefined,
      permission_mode: draft.value.permission_mode,
      revision: draft.value.revision ?? null,
    })
    launched.value = result
    store.dispatch({type: "ui:sessions", sessions: await api.listSessions()})
  } catch (failure) {
    toastError(failure)
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  window.addEventListener("bridge:handoff", onWindowOpen)
})
onUnmounted(() => {
  window.removeEventListener("bridge:handoff", onWindowOpen)
})
</script>

<template>
  <AppDialog id="handoff-dialog" size="large" labelledby="handoff-heading" :open="open" @update:open="onOpenChange">
    <div class="dialog-body handoff-dialog">
      <div class="row spread">
        <h2 id="handoff-heading">Hand off this session</h2>
        <button type="button" class="icon-button modal-close" data-dismiss :disabled="busy" aria-label="Close" title="Close" @click="close"><Icon name="close" /></button>
      </div>

      <template v-if="launched">
        <p class="handoff-done" role="status">
          Handed off to {{ launched.title }} on {{ launched.provider }} / {{ launched.model }} in {{ launched.cwd }}.
          {{ launched.duplicate ? "This handoff was already sent to this operation." : "" }}
        </p>
        <div class="dialog-actions">
          <button type="button" class="primary" @click="close">Done</button>
        </div>
      </template>
      <template v-else>
        <p class="small muted handoff-lead">
          Built from this chat's visible records and checkpoint. Only the sections you choose are sent; the full transcript, credentials, permissions and queued commands stay here.
        </p>

        <div class="handoff-grid">
          <fieldset class="handoff-sections" :disabled="busy || loading">
            <legend>Include</legend>
            <label v-for="section in SECTION_ORDER" :key="section" class="handoff-section" :data-off="!included[section]">
              <input type="checkbox" v-model="included[section]" :aria-label="'Include ' + SECTION_LABELS[section]">
              <span class="handoff-section-name">{{ SECTION_LABELS[section] }}</span>
              <textarea v-model="edited[section]" rows="2" :disabled="!included[section] || busy" :placeholder="'Nothing recorded for ' + SECTION_LABELS[section].toLowerCase()"
                :aria-label="SECTION_LABELS[section] + ' text'" spellcheck="false"></textarea>
            </label>
          </fieldset>

          <div class="handoff-destination">
            <h3>Destination</h3>
            <label>Provider
              <select v-model="provider" :disabled="busy || loading" aria-label="Destination provider">
                <option v-for="row in providers" :key="row.id" :value="row.id">{{ row.label ?? row.id }}</option>
              </select>
            </label>
            <label>Model
              <select v-if="modelChoices.length" v-model="model" :disabled="busy || loading" aria-label="Destination model">
                <option v-for="choice in modelChoices" :key="choice.id" :value="choice.id">{{ choice.label }}</option>
              </select>
              <input v-else v-model="model" :disabled="busy || loading" aria-label="Destination model" spellcheck="false">
            </label>
            <label>Folder
              <input v-model="cwd" :disabled="busy || loading" aria-label="Destination folder" spellcheck="false">
            </label>
            <label>Title
              <input v-model="title" :disabled="busy || loading" aria-label="New session title">
            </label>
            <label>Effort
              <select v-model="effort" :disabled="busy || loading" aria-label="Destination effort">
                <option v-for="level in ['low','medium','high','xhigh','max']" :key="level" :value="level">{{ level }}</option>
              </select>
            </label>
          </div>
        </div>

        <div class="handoff-preview">
          <h3>Outgoing text</h3>
          <pre class="handoff-outgoing" aria-label="Exact outgoing text" tabindex="0">{{ outgoing }}</pre>
        </div>

        <div class="dialog-actions">
          <button type="button" :disabled="busy || loading" @click="close">Cancel</button>
          <button type="button" class="primary" :disabled="disabled" @click="confirm">
            {{ busy ? "Launching…" : "Send to new session" }}
          </button>
        </div>
      </template>
    </div>
  </AppDialog>
</template>

<style scoped>
.handoff-dialog { gap: 12px; }
.handoff-lead { margin: 0; }
.handoff-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(220px, 280px); gap: 16px; align-items: start; }
.handoff-sections { display: grid; gap: 8px; border: 0; padding: 0; margin: 0; }
.handoff-sections legend { font-weight: 600; margin-bottom: 4px; }
.handoff-section { display: grid; grid-template-columns: auto 1fr; gap: 2px 8px; align-items: start; }
.handoff-section input[type=checkbox] { margin-top: 4px; }
.handoff-section-name { font-size: 13px; font-weight: 600; }
.handoff-section textarea { grid-column: 2; }
.handoff-section[data-off] textarea { opacity: .55; }
.handoff-destination { display: grid; gap: 8px; }
.handoff-destination h3, .handoff-preview h3 { font-size: 13px; margin: 0 0 4px; }
.handoff-destination label { display: grid; gap: 2px; font-size: 12px; color: var(--muted); }
.handoff-preview { display: grid; gap: 4px; }
.handoff-outgoing { margin: 0; max-height: 180px; overflow: auto; padding: 10px; border: 1px solid var(--edge); border-radius: var(--radius); background: var(--hover); font-family: var(--code-font); font-size: var(--code-size); white-space: pre-wrap; }
.handoff-done { margin: 0; }
@media (max-width: 699px) { .handoff-grid { grid-template-columns: 1fr; } }
</style>
