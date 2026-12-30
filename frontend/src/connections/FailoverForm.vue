<script setup lang="ts">
import {computed, inject, onMounted, onUnmounted, ref} from "vue"
import type {FailoverClass, FailoverDestination, Transport} from "../api/types"
import {TransportKey} from "../store/types"
import AppDialog from "../ui/AppDialog.vue"
import Icon from "../ui/Icon.vue"
import SelectMenu from "../ui/SelectMenu.vue"
import {toast} from "../ui/toasts"
import {useFailover} from "./failover"

const api = inject(TransportKey) as Transport
const {busy, failover, onTurn, load, save, resetConsent, clearTurn} = useFailover(api)

// The dialog opens from the window event `bridge:failover`, the Commands entry, the ClaudeBridge menu and the
// activity strip. The edited copy is separate from the saved answer, so Cancel keeps the saved list.
const open = ref(false)
const enabled = ref(false)
const rows = ref<FailoverDestination[]>([])
const saved = ref({enabled: false, destinations: [] as FailoverDestination[]})
const problem = ref("")
const draftProvider = ref("")
const draftModel = ref("")

const providers = computed(() => failover.value?.providers ?? [])
const providerOptions = computed(() => providers.value.map(({id, label}) => ({value: id, label})))
const providerLabel = (id: string) => providers.value.find((each) => each.id === id)?.label ?? id
const dirty = computed(() => enabled.value !== saved.value.enabled
  || JSON.stringify(rows.value) !== JSON.stringify(saved.value.destinations))
const canAdd = computed(() => Boolean(draftProvider.value && draftModel.value.trim()))

function addRow() {
  const provider = draftProvider.value, model = draftModel.value.trim()
  if (!provider || !model) return
  if (rows.value.some((row) => row.provider === provider && row.model === model)) {
    problem.value = "That destination is already in the list."
    return
  }
  rows.value = [...rows.value, {provider, model}]
  draftModel.value = ""
  problem.value = ""
  resetConsent()
}
function removeRow(at: number) {
  rows.value = rows.value.filter((_, index) => index !== at)
  resetConsent()
}
function move(at: number, by: number) {
  const to = at + by
  if (to < 0 || to >= rows.value.length) return
  const next = rows.value.slice()
  const [row] = next.splice(at, 1)
  next.splice(to, 0, row)
  rows.value = next
  resetConsent()
}
function toggle(value: boolean) {
  enabled.value = value
  resetConsent()
}

function fill(current: typeof failover.value) {
  saved.value = {enabled: current?.enabled === true, destinations: (current?.destinations ?? []).map((row) => ({...row}))}
  enabled.value = saved.value.enabled
  rows.value = saved.value.destinations.map((row) => ({...row}))
  if (!providers.value.some(({id}) => id === draftProvider.value)) draftProvider.value = providers.value[0]?.id ?? ""
}

async function show() {
  problem.value = ""
  open.value = true
  await load()
  fill(failover.value)
}

async function apply() {
  if (busy.value) return
  // The bridge owns the saved list; a row whose provider is gone cannot be saved, so it is shown, not dropped.
  const ok = await save({enabled: enabled.value, destinations: rows.value})
  if (!ok) return
  fill(failover.value)
  void toast("warning", failover.value?.enabled && failover.value.destinations.length
    ? "Failover is on. A refused request may try the approved places once, within its deadline."
    : "Failover is off. Every request stays with the provider that started it.")
  resetConsent()
}

function close() { open.value = false }
function onOpenChange(value: boolean) { if (!value) close() }

// The window event the Commands entry dispatches; the component also opens when mounted with the list in `open`.
function onEvent() { void show() }
onMounted(() => window.addEventListener("bridge:failover", onEvent))
onUnmounted(() => window.removeEventListener("bridge:failover", onEvent))

const here = "Failover is opt-in and off by default. When on, a request that hits a quota or temporary availability "
  + "failure before any output or tool use may try one approved place once, within the same deadline, and you are "
  + "told the provider that actually answered and why it switched."
const rules: {key: FailoverClass; label: string; eligible: boolean}[] = [
  {key: "quota", label: "Quota or plan limit used up", eligible: true},
  {key: "transient", label: "Overload refusal before streaming (529)", eligible: true},
  {key: "auth", label: "Sign-in, key or permission problem", eligible: false},
  {key: "policy", label: "Content or policy refusal", eligible: false},
  {key: "validation", label: "Bad or unsupported request", eligible: false},
  {key: "cancelled", label: "You stopped it", eligible: false},
]
</script>

<template>
  <AppDialog id="failover-page" size="medium" labelledby="failover-heading" :open="open" @update:open="onOpenChange">
    <div class="row spread">
      <h2 id="failover-heading">Provider failover</h2>
      <button type="button" class="icon-button modal-close" aria-label="Close" title="Close" autofocus @click="close"><Icon name="close" /></button>
    </div>
    <div class="failover-body">
      <p class="small muted failover-intro">{{ here }}</p>
      <p>Only Codex and OpenAI API requests with the same exact model ID can switch. The destination receives the text conversation and instructions and may bill you. Attachments and tool history prevent switching.</p>

      <label class="failover-switch-row">
        <span class="failover-switch-copy"><span>Turn failover on</span>
          <small class="muted">A new request still starts on the provider you chose; only a refused one switches.</small></span>
        <span class="alert-switch">
          <input type="checkbox" role="switch" :checked="enabled" :disabled="!failover" aria-label="Turn provider failover on"
            @change="toggle(($event.target as HTMLInputElement).checked)">
          <span class="alert-switch-thumb" aria-hidden="true"></span>
        </span>
      </label>

      <section class="failover-rows" aria-labelledby="failover-order-heading">
        <h3 id="failover-order-heading">Approved destinations, in order</h3>
        <ol v-if="failover" class="failover-list">
          <li v-for="(row, at) in rows" :key="row.provider + ':' + row.model" class="failover-row">
            <span class="failover-dest"><strong>{{ providerLabel(row.provider) }}</strong><small class="muted">{{ row.model }}</small></span>
            <span class="failover-actions">
              <button type="button" class="icon-button" :disabled="at === 0" :aria-label="`Move ${providerLabel(row.provider)} up`"
                title="Move up" @click="move(at, -1)"><Icon name="chevron" /></button>
              <button type="button" class="icon-button" :disabled="at === rows.length - 1" :aria-label="`Move ${providerLabel(row.provider)} down`"
                title="Move down" @click="move(at, 1)"><Icon name="chevron" /></button>
              <button type="button" class="icon-button" :aria-label="`Remove ${providerLabel(row.provider)}`" title="Remove"
                @click="removeRow(at)"><Icon name="trash" /></button>
            </span>
          </li>
          <li v-if="!rows.length" class="small muted failover-empty">No approved destination yet. A request cannot switch until one is added.</li>
        </ol>
        <ol v-else class="failover-list" aria-busy="true" aria-label="Loading destinations">
          <li v-for="n in 2" :key="n" class="failover-row" aria-hidden="true">
            <span class="failover-dest"><span class="skeleton-value" /></span>
          </li>
        </ol>
        <div class="failover-add">
          <div class="failover-add-provider">
            <SelectMenu label="Provider" :options="providerOptions" :value="draftProvider" :disabled="!failover"
              @update:value="draftProvider = $event" />
          </div>
          <label class="failover-add-model">Model
            <input v-model="draftModel" name="model" placeholder="For example gpt-6.2-sol" autocapitalize="none" autocomplete="off"
              spellcheck="false" :disabled="!failover" @keydown.enter.prevent="addRow">
          </label>
          <button type="button" class="secondary" :disabled="!canAdd" @click="addRow"><Icon name="plus" />Add</button>
        </div>
        <p class="small error" role="alert" :hidden="!problem">{{ problem }}</p>
      </section>

      <section class="failover-rules" aria-labelledby="failover-rules-heading">
        <h3 id="failover-rules-heading">What may switch</h3>
        <ul class="failover-rule-list">
          <li v-for="rule in rules" :key="rule.key" class="failover-rule" :data-eligible="rule.eligible ? '' : undefined">
            <Icon :name="rule.eligible ? 'check' : 'close'" />
            <span>{{ rule.label }}<small class="muted"> — {{ rule.eligible ? "may switch once" : "never switches" }}</small></span>
          </li>
        </ul>
        <p class="small muted">A request that already gave output or started a tool never switches: it goes to recovery
          instead. Data goes to the provider you approve; each bills its own charges. FreeRouter keeps its own routing.</p>
      </section>

      <p v-if="onTurn.original" class="small failover-last" role="status">
        <template v-if="onTurn.actual && onTurn.reason">
          This request asked {{ onTurn.original.provider }} and {{ onTurn.actual.provider }} answered ({{ onTurn.reason }}).
        </template>
        <template v-else>This request asked {{ onTurn.original.provider }}.</template>
        <button type="button" class="secondary" @click="clearTurn">Clear</button>
      </p>

      <div class="dialog-actions">
        <button type="button" :disabled="busy" @click="close">Close</button>
        <button type="submit" class="primary" :disabled="busy || !failover || !dirty" :aria-busy="busy" :hidden="!dirty"
          @click.prevent="apply">
          <span>Save</span><span class="spinner" aria-hidden="true" :hidden="!busy"></span>
        </button>
      </div>
    </div>
  </AppDialog>
</template>
