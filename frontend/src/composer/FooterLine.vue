<script setup lang="ts">
import {computed, inject, ref} from "vue"
import type {SessionPatch} from "../api/types"
import {AUTO, modelChoices, providerChoices, type Choice} from "../lib/choices"
import {effortMark, effortOptions, modeLabels, modelLabel, providerLabel, titleCase} from "../lib/labels"
import {TransportKey} from "../store/types"
import {toast} from "../ui/toasts"
import {actionPending, runAction} from "./actions"
import FolderMenu from "./FolderMenu.vue"
import FooterPicker from "./FooterPicker.vue"
import ModelPicker from "./ModelPicker.vue"
import {rememberSelection, toggleFavorite} from "./model-preferences"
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
      choices: modelChoices(providers, provider, model).map((choice) => unavailable.has(choice.value)
        ? {...choice, label: choice.label + " (Unavailable)", disabled: choice.value !== model} : choice)},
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
// A choice counts as made only once the bridge accepted it; auto routing never moves recents.
async function pick(picker: Picker, value: string): Promise<boolean> {
  if (changing.value) return false
  changing.value = true
  let saved = false
  const provider = meta.value?.provider ?? ""
  await runAction(store, "patch", async (id) => {
    const patch: SessionPatch = picker.field !== "model" ? {[picker.field]: value}
      : value === AUTO ? {auto: true} : {model: value, auto: false}
    const updated = await transport.patchSession(id, patch)
    store.dispatch({type: "ui:session", session: updated})
    saved = true
  })
  if (saved && picker.name === "model" && value !== AUTO) rememberSelection(`${provider}:${value}`)
  changing.value = false
  requestAnimationFrame(() => refs.get(picker.name)?.refocus())
  return saved
}
function star(id: string) {
  if (!toggleFavorite(id)) toast("warning", "Could not save favorites. Try again to keep this change.")
}
</script>

<template>
  <footer class="footer-line" aria-label="Session settings">
    <div class="row footer-choices">
      <template v-for="picker in pickers.slice(0, 3)" :key="picker.name">
      <FooterPicker v-if="picker.name !== 'model'" :ref="(each) => keep(picker.name, each)"
        :name="picker.name" :choices="picker.choices" :value="picker.value" :label="picker.label" :button-mark="picker.buttonMark"
        :disabled="locked" @pick="pick(picker, $event)" @opened="refreshProviders(picker.name)" />
      <ModelPicker v-else :ref="(each) => keep('model', each)" :provider="meta?.provider ?? ''" :model="meta?.model ?? ''" :auto="meta?.auto === true"
        :value="pickers[1].value" :label="pickers[1].label" :disabled="locked"
        @pick="pick(pickers[1], $event)" @star="star" @opened="refreshProviders('model')" />
      </template>
    </div>
    <FooterPicker :ref="(each) => keep('mode', each)" name="mode" :choices="pickers[3].choices" :value="pickers[3].value"
      :label="pickers[3].label" :button-mark="pickers[3].buttonMark" :disabled="locked" @pick="pick(pickers[3], $event)" />
    <div class="row footer-end">
      <StatusBand />
      <span class="run-state row" role="status"><span id="run-label" class="sr-only">{{ runLabel }}</span></span>
      <FolderMenu :disabled="locked" />
    </div>
  </footer>
</template>
