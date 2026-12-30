<script setup lang="ts">
import {computed, inject, onMounted, onUnmounted, ref, watch} from "vue"
import type {RecoveryAction, RecoveryRequest, RecoveryState} from "../api/types"
import type {Store} from "../store/types"
import {StoreKey, TransportKey} from "../store/types"
import AppDialog from "../ui/AppDialog.vue"
import Icon from "../ui/Icon.vue"
import {toastError} from "../ui/toasts"

// Smart recovery (feature 19). Opened with the window event "bridge:recovery" (see shell/workspace-actions.ts).
// Self-contained: injects the store and transport, reconciles the interrupted checkpoint with live state through
// getRecovery, and offers inspect / dismiss / edit-and-continue / hand off. Nothing is replayed or sent
// automatically; a continuation reuses the same continuation guard as the handoff.

const ACTION_LABELS: Record<RecoveryAction, string> = {
  inspect: "Inspect first", dismiss: "Dismiss", handoff: "Hand off", continue: "Edit and continue",
}

const store = inject(StoreKey) as Store
const api = inject(TransportKey)!

const open = ref(false)
const state = ref<RecoveryState | null>(null)
const loading = ref(false)
const busy = ref(false)
const dismissed = ref(false)
// The edited continuation text, starting from the last confirmed edit / uncertain tool summary.
const draft = ref("")
const mode = ref<"inspect" | "continue">("inspect")
let operationId = ""

const toolLabel = (tool: RecoveryState["uncertain_tools"][number]) =>
  tool.name ? `${tool.name}${tool.started_at != null ? ` · ${new Date(Math.round(tool.started_at * 1000)).toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}` : ""}` : "Uncertain tool"

async function load() {
  dismissed.value = false
  const id = store.state.activeId
  if (!id) return
  loading.value = true
  try {
    const next = await api.getRecovery(id)
    if (!open.value || id !== store.state.activeId) return
    state.value = next
    draft.value = buildDraft(next)
    mode.value = next.interrupted && !next.needs_inspection ? "continue" : "inspect"
  } catch (failure) {
    toastError(failure)
  } finally {
    loading.value = false
  }
}

function buildDraft(next: RecoveryState): string {
  const lines: string[] = []
  if (next.confirmed_edits.length) {
    lines.push("Last confirmed edits:")
    for (const path of next.confirmed_edits) lines.push(`- ${path}`)
    lines.push("")
  }
  if (next.uncertain_tools.length) {
    lines.push("Uncertain actions — decide before continuing:")
    for (const tool of next.uncertain_tools) lines.push(`- ${toolLabel(tool)}`)
    lines.push("")
  }
  if (Object.keys(next.outstanding).length) {
    lines.push("Outstanding tasks: " + Object.entries(next.outstanding).map(([name, count]) => `${count} ${name}`).join(", "))
    lines.push("")
  }
  if (next.last_tool) lines.push(`Last tool: ${toolLabel(next.last_tool)} · ${next.last_tool.outcome ?? "unknown"}`)
  return lines.join("\n").trimEnd() || "Continue this session from the last confirmed step."
}

function onWindowOpen() {
  open.value = true
  void load()
}
function close() {
  open.value = false
  state.value = null
  dismissed.value = false
}
function onOpenChange(value: boolean) {
  if (!value) close()
}

function nextOperation() {
  operationId = (crypto.randomUUID?.() ?? String(Date.now())).slice(0, 120)
  return operationId
}

async function act(action: RecoveryAction) {
  if (busy.value || !state.value) return
  busy.value = true
  try {
    if (action === "dismiss") {
      const result = await api.actOnRecovery(store.state.activeId!, {action: "dismiss", operation_id: nextOperation(), text: ""})
      dismissed.value = true
      return
    }
    if (action === "handoff" || action === "inspect") {
      close()
      window.dispatchEvent(new Event(action === "handoff" ? "bridge:handoff" : "bridge:changes"))
      return
    }
    const result = await api.actOnRecovery(store.state.activeId!, {
      action, operation_id: nextOperation(), text: draft.value.trim(),
      cwd: state.value.cwd || undefined, title: `Recovery of ${state.value.title}`, revision: state.value.revision ?? null,
    })
    close()
    if (result.launched) {
      store.dispatch({type: "ui:sessions", sessions: await api.listSessions()})
      store.actions.select(result.launched.session_id)
    }
  } catch (failure) {
    toastError(failure)
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  window.addEventListener("bridge:recovery", onWindowOpen)
})
onUnmounted(() => {
  window.removeEventListener("bridge:recovery", onWindowOpen)
})
</script>

<template>
  <AppDialog id="recovery-panel" size="large" labelledby="recovery-heading" :open="open" @update:open="onOpenChange">
    <div class="dialog-body recovery-dialog">
      <div class="row spread">
        <h2 id="recovery-heading">Recover this session</h2>
        <button type="button" class="icon-button modal-close" data-dismiss :disabled="busy" aria-label="Close" title="Close" @click="close"><Icon name="close" /></button>
      </div>

      <template v-if="dismissed">
        <p class="recovery-done" role="status">Dismissed. Nothing was replayed and the original session stays unchanged.</p>
        <div class="dialog-actions"><button type="button" class="primary" @click="close">Done</button></div>
      </template>
      <template v-else-if="state">
        <div class="recovery-meta">
          <span>{{ state.connection === "open" ? "Connected" : "Disconnected" }} · {{ state.state }}</span>
          <span v-if="state.needs_inspection" class="recovery-warning">Inspection needed before continuing</span>
        </div>

        <p class="small muted recovery-lead">
          A checkpoint shows this turn was interrupted. A disconnected browser alone does not mean the run failed — live state is checked first. Nothing is replayed or sent automatically.
        </p>

        <div class="recovery-grid">
          <fieldset class="recovery-evidence" :disabled="busy || loading">
            <legend>Evidence</legend>
            <ul v-if="state.confirmed_edits.length" class="recovery-list">
              <li v-for="(path, index) in state.confirmed_edits" :key="index">{{ path }}</li>
            </ul>
            <ul v-if="state.uncertain_tools.length" class="recovery-list">
              <li v-for="(tool, index) in state.uncertain_tools" :key="index" class="recovery-uncertain">{{ toolLabel(tool) }}</li>
            </ul>
            <p v-if="!state.confirmed_edits.length && !state.uncertain_tools.length" class="small muted">No recorded edits or uncertain tools.</p>
          </fieldset>

          <div class="recovery-action">
            <h3>What next</h3>
            <button type="button" class="recovery-choice" :class="{active: mode === 'inspect'}" :disabled="busy || loading" @click="act('inspect')">
              <Icon name="eye" /> Inspect first
            </button>
            <button type="button" class="recovery-choice" :class="{active: mode === 'continue'}" :disabled="busy || loading || state.needs_inspection || !state.interrupted"
              @click="mode = 'continue'">
              <Icon name="edit" /> Edit and continue
            </button>
            <button type="button" class="recovery-choice" :disabled="busy || loading" @click="act('handoff')">
              <Icon name="fork" /> Hand off to another session
            </button>
            <button type="button" class="recovery-choice danger" :disabled="busy || loading" @click="act('dismiss')">
              <Icon name="close" /> Dismiss
            </button>
          </div>
        </div>

        <div v-if="mode === 'continue' && state.interrupted && !state.needs_inspection" class="recovery-continue">
          <h3>Continuation</h3>
          <textarea v-model="draft" rows="5" :disabled="busy || loading" aria-label="Continuation text" spellcheck="false">{{ draft }}</textarea>
          <p class="small muted">This text starts the next turn in a new linked session. Nothing here touches the original turn.</p>
        </div>

        <div class="dialog-actions">
          <button type="button" :disabled="busy || loading" @click="close">Cancel</button>
          <button type="button" class="primary" :disabled="busy || loading || (mode !== 'continue' && mode !== 'inspect')" @click="act(mode === 'continue' ? 'continue' : 'inspect')">
            {{ busy ? "Working…" : mode === 'continue' ? "Continue" : "Inspect" }}
          </button>
        </div>
      </template>
      <template v-else>
        <p class="small muted">Open a chat to recover its interrupted turn.</p>
      </template>
    </div>
  </AppDialog>
</template>

<style scoped>
.recovery-dialog { gap: 12px; }
.recovery-lead { margin: 0; }
.recovery-meta { display: flex; gap: 10px; align-items: baseline; flex-wrap: wrap; margin-bottom: 6px; }
.recovery-meta span { font-size: 12px; }
.recovery-warning { color: var(--warning, #b07d12); font-weight: 600; }
.recovery-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(240px, 300px); gap: 16px; align-items: start; }
.recovery-evidence { border: 0; padding: 0; margin: 0; display: grid; gap: 8px; }
.recovery-evidence legend { font-weight: 600; margin-bottom: 4px; }
.recovery-list { margin: 0; padding: 0 0 0 18px; color: var(--muted); font-size: 13px; }
.recovery-uncertain { color: var(--danger, #c0392b); }
.recovery-action { display: grid; gap: 6px; }
.recovery-action h3 { font-size: 13px; margin: 0 0 4px; }
.recovery-choice { display: grid; grid-template-columns: auto 1fr; gap: 6px; align-items: center; border: 1px solid var(--edge); background: var(--panel); padding: 8px 10px; border-radius: var(--radius); text-align: left; cursor: pointer; font-size: 13px; }
.recovery-choice:not([disabled]):hover { background: var(--hover); }
.recovery-choice.active { border-color: var(--accent); background: var(--accent-soft); }
.recovery-choice[disabled] { opacity: .6; cursor: not-allowed; }
.recovery-continue { display: grid; gap: 6px; margin-top: 8px; }
.recovery-continue h3 { font-size: 13px; margin: 0; }
.recovery-continue textarea { width: 100%; min-height: 90px; font-family: inherit; }
.recovery-done { margin: 0; }
@media (max-width: 699px) { .recovery-grid { grid-template-columns: 1fr; } }
</style>
