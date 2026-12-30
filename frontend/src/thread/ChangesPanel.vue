<script setup lang="ts">
import {computed, inject, onMounted, onUnmounted, ref} from "vue"
import type {SessionChanges, Transport} from "../api/types"
import type {Store} from "../store/types"
import {StoreKey, TransportKey} from "../store/types"
import {copyText} from "../ui/clipboard"
import AppDialog from "../ui/AppDialog.vue"
import Icon from "../ui/Icon.vue"
import {press} from "../ui/usePress"
import {toast, toastError} from "../ui/toasts"
import DiffView from "./DiffView.vue"
import {attributed, buildChanges, diffText, forTurn, turnLabel, turnsIn, unattributed, type ChangeRow} from "./changes"
import {findMessage, revealTarget} from "./reveal-target"

// Consolidated changes (feature 15). Self-contained: injects the store and transport, opens on the
// "bridge:changes" window event (see shell/workspace-actions.ts) and reads the active chat's recorded
// successful edits through getChanges. Read-only: no undo, staging or commits.

const store = inject(StoreKey) as Store
const api = inject(TransportKey) as Transport

const LIMIT = 40000
const open = ref(false)
const loading = ref(false)
const report = ref<SessionChanges | null>(null)
const failed = ref("")
const turn = ref<string | null>(null)
const selected = ref<string | null>(null)
let stamp = 0

const view = computed(() => buildChanges(report.value, store.state.activeId ? store.state.byId[store.state.activeId] : undefined))
const turns = computed(() => turnsIn(view.value))
const shown = computed(() => forTurn(view.value, turn.value))
const rows = computed(() => attributed(shown.value))
const loose = computed(() => unattributed(shown.value))
const looseAll = computed(() => unattributed(view.value))
const active = computed(() => rows.value.find((row) => row.path === selected.value) ?? loose.value.find((row) => row.path === selected.value) ?? rows.value[0] ?? loose.value[0] ?? null)
const nothingAtAll = computed(() => !loading.value && !failed.value && !view.value.files.length)

async function load() {
  const id = store.state.activeId
  if (!id) {
    report.value = null
    return
  }
  const mine = ++stamp
  loading.value = true
  failed.value = ""
  try {
    const next = await api.getChanges(id)
    if (mine !== stamp) return
    report.value = next
  } catch (error) {
    if (mine !== stamp) return
    report.value = null
    failed.value = error instanceof Error ? error.message : "Could not load changes."
    toastError(error)
  } finally {
    if (mine === stamp && loading.value) loading.value = false
  }
}

function show() {
  open.value = true
  turn.value = null
  selected.value = null
  void load()
}

function pick(path: string) {
  selected.value = path
}

function onTurn(value: string) {
  turn.value = value || null
  if (selected.value && !shown.value.files.some((file) => file.path === selected.value)) selected.value = null
}

async function jump(id: string) {
  const detail = {turn: id}
  const handled = window.dispatchEvent(new CustomEvent("bridge:changes-turn", {detail, cancelable: true}))
  if (!handled) return
  open.value = false
  const history = document.getElementById("history")
  const ok = await revealTarget(history ?? undefined, findMessage(history ?? undefined, id))
  if (!ok) toast("warning", "That turn is no longer in this chat.")
}

async function copy(button: HTMLElement | null, text: string, ok: string) {
  if (!button) return
  await press(button, () => copyText(text), {tip: ok, failTip: "Copy failed"})
}

function counts(row: ChangeRow): string {
  const known = row.coverage !== "unknown"
  return known ? `+${row.added} −${row.removed}` : "counts unknown"
}

function lineLabel(row: ChangeRow): string {
  if (row.coverage === "unknown") return "counts unknown"
  if (row.coverage === "partial") return `+${row.added} −${row.removed} (partial)`
  return `+${row.added} −${row.removed}`
}

function turnName(id: string): string {
  return turnLabel(id)
}

function onWindowOpen() {
  show()
}

onMounted(() => window.addEventListener("bridge:changes", onWindowOpen))
onUnmounted(() => window.removeEventListener("bridge:changes", onWindowOpen))

function onOpenChange(value: boolean) {
  if (!value) open.value = false
}
</script>

<template>
  <AppDialog id="changes-dialog" size="large" labelledby="changes-heading" :open="open" @update:open="onOpenChange">
    <div class="dialog-body changes-panel">
      <div class="row spread">
        <h2 id="changes-heading">Changes in this chat</h2>
        <button type="button" class="icon-button modal-close" data-dismiss autofocus aria-label="Close" title="Close" @click="open = false"><Icon name="close" /></button>
      </div>
      <p class="small muted changes-lead">
        Files this chat changed, grouped by path. Read-only: nothing here is undone, staged or committed, and your other working changes stay as they are.
      </p>

      <div v-if="view.files.length" class="row changes-bar">
        <label class="changes-filter">Turn
          <select :value="turn ?? ''" aria-label="Filter changes to one turn" @change="onTurn(($event.target as HTMLSelectElement).value)">
            <option value="">All turns ({{ view.counts.files }})</option>
            <option v-for="id in turns" :key="id" :value="id">{{ turnName(id) }}</option>
          </select>
        </label>
        <p v-if="shown.scope === 'remote'" class="small muted changes-note" role="note">Remote workspace: no local file contents are read, so only the recorded line counts are shown.</p>
      </div>

      <div v-if="loading" class="changes-grid" aria-busy="true">
        <div class="changes-list" aria-hidden="true">
          <div v-for="n in 4" :key="n" class="changes-row"><span class="skeleton-value" /></div>
        </div>
        <div class="changes-detail" aria-hidden="true"><div class="skeleton-value changes-skel" /></div>
      </div>

      <p v-else-if="failed" class="small changes-failed" role="alert">
        Could not load the changes for this chat. <button type="button" class="secondary" @click="load"><Icon name="retry" /> Try again</button>
      </p>

      <p v-else-if="nothingAtAll" class="small muted changes-empty">No edits were recorded in this chat yet.</p>

      <div v-else class="changes-grid">
        <nav class="changes-list" aria-label="Changed files">
          <template v-if="rows.length">
            <button v-for="row in rows" :key="row.path" type="button" class="changes-row" :class="{selected: active?.path === row.path}"
              :aria-current="active?.path === row.path ? 'true' : undefined" @click="pick(row.path)">
              <Icon name="file" />
              <span class="changes-row-main">
                <span class="changes-row-path mono" :title="row.path">{{ row.path }}</span>
                <span class="changes-row-meta">
                  <span class="small mono" :class="row.coverage === 'unknown' ? 'muted' : ''">{{ lineLabel(row) }}</span>
                  <span v-for="id in row.turns" :key="id" class="changes-turn">{{ turnName(id) }}</span>
                  <span v-if="row.gaps.includes('edited_more_than_once')" class="changes-gap">edited more than once</span>
                </span>
              </span>
            </button>
          </template>
          <p v-else class="small muted changes-none">No attributed edits for this turn.</p>

          <template v-if="loose.length">
            <h3 class="changes-group">Unattributed differences</h3>
            <p class="small muted changes-group-lead">These could not be tied to a recorded edit, so the chat makes no claim of authorship.</p>
            <button v-for="row in loose" :key="row.path" type="button" class="changes-row loose" :class="{selected: active?.path === row.path}"
              :aria-current="active?.path === row.path ? 'true' : undefined" @click="pick(row.path)">
              <Icon name="alert" />
              <span class="changes-row-main">
                <span class="changes-row-path mono" :title="row.path">{{ row.path }}</span>
                <span class="changes-row-meta"><span class="small muted">{{ row.reason ?? "changed elsewhere" }}</span></span>
              </span>
            </button>
          </template>
        </nav>

        <section v-if="active" class="changes-detail" aria-label="Diff for the selected file">
          <div class="row spread changes-detail-head">
            <strong class="mono changes-detail-path" :title="active.path">{{ active.path }}</strong>
            <span class="row">
              <span class="small mono" :class="active.coverage === 'unknown' ? 'muted' : ''">{{ counts(active) }}</span>
              <button type="button" class="icon-button" aria-label="Copy file path" title="Copy file path" @click="copy($event.currentTarget as HTMLElement, active.path, 'Path copied')"><Icon name="copy" /></button>
              <button type="button" class="icon-button" aria-label="Copy diff" title="Copy diff" @click="copy($event.currentTarget as HTMLElement, diffText(active), 'Diff copied')"><Icon name="copy" /></button>
            </span>
          </div>

          <div class="changes-turn-links" v-if="active.turns.length">
            <span class="small muted">Edited in</span>
            <button v-for="id in active.turns" :key="id" type="button" class="changes-link" @click="jump(id)">{{ turnName(id) }}</button>
          </div>

          <div class="changes-diffs">
            <template v-if="active.diffs.length">
              <div v-for="entry in active.diffs" :key="entry.toolId" class="changes-diff">
                <p class="small muted changes-diff-turn">Turn {{ turnName(entry.turn) }} · <span class="mono">{{ entry.toolId }}</span></p>
                <DiffView :diff="entry.diff" />
              </div>
            </template>
            <p v-else class="small muted changes-fallback">{{ active.fallback ?? "No recorded diff text is available for this edit." }}</p>
          </div>
        </section>
        <section v-else class="changes-detail changes-detail-empty" aria-label="Diff for the selected file">
          <p class="small muted">Select a file to see its diff.</p>
        </section>
      </div>
    </div>
  </AppDialog>
</template>

<style scoped>
.changes-panel { display: flex; flex-direction: column; gap: 8px; }
.changes-lead { margin: 0; }
.changes-bar { gap: 12px; align-items: center; flex: none; }
.changes-filter { display: inline-flex; align-items: center; gap: 6px; font-size: 13px; color: var(--muted); }
.changes-note { margin: 0; }
.changes-grid { flex: 1; min-height: 0; display: grid; grid-template-columns: minmax(200px, 280px) minmax(0, 1fr); gap: 12px; }
.changes-list { display: flex; flex-direction: column; gap: 2px; min-height: 0; overflow-y: auto; scrollbar-gutter: stable; border: 1px solid var(--line); border-radius: var(--radius); padding: 4px; }
.changes-row { display: flex; gap: 8px; align-items: flex-start; width: 100%; padding: 6px 8px; text-align: left; border-radius: var(--radius); }
.changes-row:is(:hover, [data-lit]):not(:disabled) { background: var(--hover); }
.changes-row.selected { background: var(--accent-soft); }
.changes-row .icon { flex: none; width: 14px; height: 14px; margin-top: 2px; color: var(--muted); }
.changes-row-main { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.changes-row-path { font-size: 12px; overflow-wrap: anywhere; }
.changes-row-meta { display: flex; flex-wrap: wrap; gap: 4px 8px; align-items: center; }
.changes-turn, .changes-gap { font-size: 11px; color: var(--muted); }
.changes-gap { color: var(--warn); }
.changes-group { margin: 8px 4px 0; font-size: 12px; font-weight: 600; color: var(--muted); }
.changes-group-lead { margin: 0 4px 4px; }
.changes-none, .changes-empty, .changes-failed { margin: 0; }
.changes-failed .secondary { margin-left: 6px; }
.changes-detail { display: flex; flex-direction: column; gap: 8px; min-height: 0; min-width: 0; overflow-y: auto; scrollbar-gutter: stable; }
.changes-detail-empty { align-items: center; justify-content: center; }
.changes-detail-head { gap: 8px; }
.changes-detail-path { min-width: 0; overflow-wrap: anywhere; }
.changes-turn-links { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.changes-link { font-size: 12px; padding: 2px 8px; border: 1px solid var(--line); border-radius: var(--radius); background: var(--surface); }
.changes-link:is(:hover, [data-lit]) { background: var(--hover); }
.changes-diffs { display: flex; flex-direction: column; gap: 10px; }
.changes-diff { display: flex; flex-direction: column; gap: 4px; }
.changes-diff-turn { margin: 0; }
.changes-fallback { margin: 0; }
.changes-skel { min-height: 120px; }
@media (max-width: 699px) { .changes-grid { grid-template-columns: 1fr; } }
</style>
