<script setup lang="ts">
import {computed, onUnmounted, ref} from "vue"
import Icon from "../ui/Icon.vue"
import {toastError} from "../ui/toasts"
import {bindingFromEvent, bindingLabel, collisions, DEFAULT_BINDINGS, hintFor, isReserved, sameBinding,
  shortcutActions, shortcutSettings, type Binding, type ShortcutId} from "../shell/shortcuts"

const settings = shortcutSettings()
const query = ref("")
const capturing = ref<ShortcutId | null>(null)
const pending = ref<{id: ShortcutId; binding: Binding} | null>(null)
const failed = ref(false)

const rows = computed(() => {
  const needle = query.value.trim().toLowerCase()
  return shortcutActions().filter(({label, alias}) => !needle || (label + " " + alias).toLowerCase().includes(needle))
    .map((action) => ({action, binding: settings.bindings[action.id], hint: hintFor(action.id)}))
})
const here = computed(() => settings.scope === "device" ? "Saved in this browser on this computer only."
  : "This shared server cannot tell users apart, so these shortcuts last for this session only.")
const clash = computed(() => pending.value ? collisions(settings.bindings, pending.value.binding, pending.value.id) : [])

function apply(next: Record<ShortcutId, Binding>): void {
  failed.value = !settings.saveBindings(next)
}
function assign(id: ShortcutId, binding: Binding): void {
  const next = {...settings.bindings, [id]: binding}
  // Somebody else held it: the explicit reassignment takes it over and leaves them unset.
  for (const other of collisions(settings.bindings, binding, id)) next[other.id] = {key: "", mod: false, shift: false, alt: false}
  apply(next)
}

function release() {
  window.removeEventListener("keydown", onCapture, true)
}
function onCapture(event: KeyboardEvent) {
  if (!capturing.value || event.isComposing || event.keyCode === 229) return
  event.preventDefault()
  event.stopImmediatePropagation()
  if (event.key === "Escape") { release(); capturing.value = null; return }
  const binding = bindingFromEvent(event)
  if (!binding) return // a bare modifier keeps listening
  if (isReserved(binding)) { toastError(new Error(`“${bindingLabel(binding)}” is reserved by the browser or an editor. Choose another.`)); return }
  pending.value = {id: capturing.value, binding}
  release()
  capturing.value = null
}

function capture(id: ShortcutId) {
  pending.value = null
  capturing.value = id
  release()
  window.addEventListener("keydown", onCapture, true)
}
function confirm() {
  const job = pending.value
  pending.value = null
  if (job) assign(job.id, job.binding)
}
function cancel() {
  pending.value = null
  release()
  capturing.value = null
}
function clear(id: ShortcutId) {
  assign(id, {key: "", mod: false, shift: false, alt: false})
}
function restore(id: ShortcutId) {
  assign(id, {...DEFAULT_BINDINGS[id]})
}
function resetAll() {
  cancel()
  apply({...DEFAULT_BINDINGS})
}
function retry() {
  failed.value = !settings.saveBindings({...settings.bindings})
}
onUnmounted(release)
const labelOf = (id: ShortcutId) => shortcutActions().find(({id: each}) => each === id)!.label
const sameDefault = (id: ShortcutId, binding: Binding) => sameBinding(binding, DEFAULT_BINDINGS[id])
</script>

<template>
  <section class="settings-shortcuts" aria-labelledby="settings-shortcuts-heading">
    <h3 id="settings-shortcuts-heading">Keyboard shortcuts</h3>
    <p class="small muted">{{ here }} Press a shortcut to change it; Escape cancels a capture, and a combination the browser or an editor owns is refused.</p>
    <div class="row shortcuts-tools">
      <input v-model="query" type="search" aria-label="Find an action" placeholder="Find an action" autocomplete="off" spellcheck="false">
      <button type="button" class="secondary" @click="resetAll"><Icon name="retry" />Reset all</button>
    </div>
    <ul class="shortcut-list" aria-label="Shortcut actions">
      <li v-for="row in rows" :key="row.action.id" class="shortcut-row">
        <span class="shortcut-copy"><span>{{ row.action.label }}</span><small class="muted">{{ row.action.alias }}</small></span>
        <span class="shortcut-keys">
          <span v-if="capturing === row.action.id" class="shortcut-capture" role="status">Press a combination…</span>
          <template v-else>
            <button type="button" class="shortcut-chip" :class="{unset: !row.binding.key}"
              :aria-label="row.binding.key ? `Change ${row.action.label}, now ${bindingLabel(row.binding)}` : `Set a key for ${row.action.label}`"
              @click="capture(row.action.id)">{{ row.hint }}</button>
            <button v-if="row.binding.key" type="button" class="icon-button" :aria-label="`Clear ${row.action.label}`" title="Clear"
              @click="clear(row.action.id)"><Icon name="close" /></button>
            <button v-if="!sameDefault(row.action.id, row.binding)" type="button" class="icon-button" :aria-label="`Restore the default for ${row.action.label}`" title="Restore default"
              @click="restore(row.action.id)"><Icon name="retry" /></button>
          </template>
        </span>
      </li>
      <li v-if="!rows.length" class="small muted folder-empty">No actions match “{{ query.trim() }}”.</li>
    </ul>

    <div v-if="pending" class="shortcut-confirm" role="alertdialog" aria-label="Confirm shortcut">
      <p class="small">
        Set <strong>{{ labelOf(pending.id) }}</strong> to <strong>{{ bindingLabel(pending.binding) }}</strong>?
        <template v-if="clash.length">It is used by {{ clash.map((each) => each.label).join(", ") }} — that action becomes unset.</template>
      </p>
      <div class="row">
        <button type="button" class="primary" @click="confirm">Assign</button>
        <button type="button" @click="cancel">Cancel</button>
      </div>
    </div>

    <p v-if="failed" class="small error shortcut-failed" role="alert">These shortcuts are not saved and will be lost when you close the page.
      <button type="button" class="secondary" @click="retry">Try again</button>
    </p>
  </section>
</template>
