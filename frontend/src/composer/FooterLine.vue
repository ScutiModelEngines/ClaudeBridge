<script setup lang="ts">
import {computed, inject, ref} from "vue"
import type {SessionPatch} from "../api/types"
import {AUTO, autoChoice, modelChoices, providerChoices, type Choice} from "../lib/choices"
import {effortMark, effortOptions, modeLabels, modelLabel, providerLabel, titleCase} from "../lib/labels"
import {TransportKey} from "../store/types"
import Icon from "../ui/Icon.vue"
import {actionPending, runAction} from "./actions"
import FooterPicker from "./FooterPicker.vue"
import StatusBand from "./StatusBand.vue"
import {useActiveSession} from "./useActiveSession"

const props = defineProps<{loading?: boolean}>()
const transport = inject(TransportKey)!
const {store, activeId, session, busy, waiting} = useActiveSession()

const stateLabels: Record<string, string> = {
  idle: "Idle", requesting: "Requesting", streaming: "Streaming",
  waiting_permission: "Awaiting permission", stopped: "Stopped", error: "Error",
}
const connectionLabels: Record<string, string> = {closed: "Disconnected", reconnecting: "Reconnecting", connecting: "Connecting"}
const runLabel = computed(() => {
  const target = session.value
  if (props.loading) return "Loading sessions"
  if (!target) return "No session"
  if (target.starting) return "Starting"
  if (waiting.value) return "Awaiting permission"
  if (busy.value) return "Working"
  return connectionLabels[target.connection ?? ""]
    ?? (target.backgroundTasks ? "Background work in progress" : target.status === "idle" ? "Ready" : stateLabels[target.status])
})

const meta = computed(() => session.value?.meta)
const locked = computed(() => !meta.value || waiting.value || busy.value || Boolean(session.value?.starting)
  || actionPending(activeId.value, "patch"))
const cwd = computed(() => meta.value?.cwd ?? "")
const folder = computed(() => cwd.value.split(/[\\/]/).filter(Boolean).pop() ?? cwd.value)

interface Picker {
  name: "provider" | "model" | "effort" | "mode"
  field: "provider" | "model" | "effort" | "permission_mode"
  value: string
  label: string
  buttonMark?: string
  choices: Choice[]
}

// A saved value that is no longer offered stays in its list.
function listed(values: string[], current: string): string[] {
  return current && !values.includes(current) ? [...values, current] : values
}

const pickers = computed<Picker[]>(() => {
  const providers = store.state.providers
  const provider = meta.value?.provider ?? ""
  const model = meta.value?.model ?? ""
  const auto = meta.value?.auto === true
  const modelName = model ? modelLabel(providers, provider, model) : "Model"
  const effort = meta.value?.effort ?? ""
  const mode = meta.value?.permission_mode ?? ""
  const unavailable = new Set(providers.find(({id}) => id === provider)?.unavailable_models ?? [])
  const modeName = (value: string) => (modeLabels as Record<string, string>)[value] ?? value
  return [
    {name: "provider", field: "provider", value: provider, buttonMark: "p-" + provider,
      label: provider ? providerLabel(provider, providers) : "Provider", choices: providerChoices(providers, provider)},
    {name: "model", field: "model", value: auto ? AUTO : model, label: auto ? "Auto · " + modelName : modelName,
      choices: [...autoChoice(providers, provider), ...modelChoices(providers, provider, model).map((choice) => unavailable.has(choice.value)
        ? {...choice, label: choice.label + " (Unavailable)", disabled: choice.value !== model} : choice)]},
    {name: "effort", field: "effort", value: effort, buttonMark: effort ? effortMark(effort) : "–",
      label: effort ? titleCase(effort) + " effort" : "Effort",
      choices: listed(effortOptions, effort).map((value) => ({value, label: effortMark(value) + " · " + titleCase(value) + " effort"}))},
    {name: "mode", field: "permission_mode", value: mode, buttonMark: "m-" + mode, label: modeName(mode) || "Permission mode",
      choices: listed(Object.keys(modeLabels), mode).map((value) => ({value, label: modeName(value), mark: "m-" + value}))},
  ]
})

const refs = new Map<string, InstanceType<typeof FooterPicker>>()
const keep = (name: string, picker: unknown) => {
  if (picker) refs.set(name, picker as InstanceType<typeof FooterPicker>)
}
const changing = ref(false)
// Availability changes while the page is open (a FreeRouter route reaches or leaves its limit): ask again.
function refreshProviders(name: string) {
  if (name === "provider" || name === "model") store.actions.loadProviders({refresh: true}).catch(() => {})
}
async function pick(picker: Picker, value: string) {
  if (changing.value) return
  changing.value = true
  await runAction(store, "patch", async (id) => {
    const patch: SessionPatch = picker.field !== "model" ? {[picker.field]: value}
      : value === AUTO ? {auto: true} : {model: value, auto: false}
    const updated = await transport.patchSession(id, patch)
    store.dispatch({type: "ui:session", session: updated})
  })
  changing.value = false
  requestAnimationFrame(() => refs.get(picker.name)?.refocus())
}
const changeFolder = () => runAction(store, "patch", () => store.actions.setFolder())
</script>

<template>
  <footer class="footer-line" aria-label="Session settings">
    <div class="row footer-choices">
      <FooterPicker v-for="picker in pickers.slice(0, 3)" :key="picker.name" :ref="(each) => keep(picker.name, each)"
        :name="picker.name" :choices="picker.choices" :value="picker.value" :label="picker.label" :button-mark="picker.buttonMark"
        :disabled="locked" @pick="pick(picker, $event)" @opened="refreshProviders(picker.name)" />
    </div>
    <FooterPicker :ref="(each) => keep('mode', each)" name="mode" :choices="pickers[3].choices" :value="pickers[3].value"
      :label="pickers[3].label" :button-mark="pickers[3].buttonMark" :disabled="locked" @pick="pick(pickers[3], $event)" />
    <div class="row footer-end">
      <StatusBand />
      <span class="run-state row" role="status"><span id="run-label" class="sr-only">{{ runLabel }}</span></span>
      <button id="folder-button" type="button" :title="cwd ? 'Change folder: ' + cwd : 'Change folder'" :disabled="locked" @click="changeFolder">
        <Icon name="folder" /><span id="folder-label">{{ cwd ? folder : "No folder" }}</span>
      </button>
    </div>
  </footer>
</template>
