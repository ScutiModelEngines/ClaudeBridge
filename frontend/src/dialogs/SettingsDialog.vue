<script setup lang="ts">
import {computed, inject, nextTick, ref, watch} from "vue"
import type {ProviderRow, Settings, Transport} from "../api/types"
import type {Store} from "../store/types"
import {StoreKey, TransportKey} from "../store/types"
import {availableModels, choose, providerChoices, type Choice} from "../lib/choices"
import {effortMark, effortOptions, modeLabels, titleCase} from "../lib/labels"
import {useDialogs} from "../ui/dialogs"
import AppDialog from "../ui/AppDialog.vue"
import SelectMenu from "../ui/SelectMenu.vue"
import Icon from "../ui/Icon.vue"

const store = inject(StoreKey) as Store
const api = inject(TransportKey) as Transport
const dialogs = useDialogs()
const open = computed(() => dialogs.state.settings?.open === true)

const providerOptions = ref<Choice[]>([])
const modelOptions = ref<Choice[]>([])
const effortChoicesList = ref<Choice[]>([])
const modeChoicesList = ref<Choice[]>([])
const cwd = ref("")
const provider = ref("")
const model = ref("")
const effort = ref("")
const mode = ref("")
const cwdReadOnly = ref(false)
const error = ref("")
const busy = ref(false)
const browseBusy = ref(false)
const saveButton = ref<HTMLButtonElement>()
const cwdInput = ref<HTMLInputElement>()
const providerMenu = ref<InstanceType<typeof SelectMenu>>()

const warningVisible = computed(() => mode.value === "bypassPermissions")

let opening = 0
let saving: Promise<Settings> | undefined

function messageOf(failure: unknown): string {
  return failure instanceof Error ? failure.message : String(failure)
}
function onOpenChange(value: boolean) {
  if (!value) dialogs.close("settings")
}

function chooseModels(providers: readonly ProviderRow[], providerId: string, selected?: string): string {
  const {options, value} = availableModels(providers, providerId, selected)
  modelOptions.value = options
  return value
}

function onProviderChange(value: string) {
  provider.value = value
  model.value = chooseModels(store.state.providers, value)
}

async function openDialog() {
  const version = ++opening
  providerOptions.value = []
  modelOptions.value = []
  effortChoicesList.value = []
  modeChoicesList.value = []
  provider.value = ""
  model.value = ""
  effort.value = ""
  mode.value = ""
  cwd.value = ""
  cwdReadOnly.value = true
  error.value = ""
  busy.value = true
  try {
    await saving?.catch(() => {})
    const [defaults, providers] = await Promise.all([api.getSettings(), store.actions.loadProviders()])
    if (!open.value || version !== opening) return
    const providerList = providerChoices(providers, defaults.default_provider)
    providerOptions.value = providerList
    provider.value = choose(providerList, defaults.default_provider)
    const wantedModel = provider.value === defaults.default_provider ? defaults.default_model : undefined
    model.value = chooseModels(providers, provider.value, wantedModel)
    const efforts = effortOptions.map((value) => ({value, label: titleCase(value), mark: effortMark(value)}))
    effortChoicesList.value = efforts
    effort.value = choose(efforts, defaults.default_effort)
    const modes = Object.entries(modeLabels).map(([value, label]) => ({value, label, mark: `m-${value}`}))
    modeChoicesList.value = modes
    mode.value = choose(modes, defaults.default_permission_mode)
    cwd.value = defaults.default_cwd ?? ""
    cwdReadOnly.value = false
  } catch (failure) {
    if (open.value && version === opening) error.value = messageOf(failure)
  } finally {
    if (open.value && version === opening) {
      busy.value = false
      await nextTick()
      if (open.value && version === opening) (providerMenu.value?.$el as HTMLElement | undefined)?.querySelector<HTMLButtonElement>(".dropdown-button")?.focus()
    }
  }
}

async function submit() {
  if (busy.value || !model.value) return
  const version = opening
  const values: Settings = {
    default_cwd: cwd.value.trim(),
    default_provider: provider.value,
    default_model: model.value,
    default_effort: effort.value,
    default_permission_mode: mode.value,
  }
  error.value = ""
  busy.value = true
  try {
    saving = api.putSettings(values)
    await saving
    if (open.value && version === opening) dialogs.close("settings")
  } catch (failure) {
    if (open.value && version === opening) error.value = messageOf(failure)
  } finally {
    saving = undefined
    if (open.value && version === opening) {
      busy.value = false
      await nextTick()
      if (open.value && version === opening) saveButton.value?.focus()
    }
  }
}

// The browser cannot read a folder path, so the bridge opens the Windows folder dialog.
async function browse() {
  if (browseBusy.value) return
  const version = opening
  browseBusy.value = true
  try {
    const {path} = await api.pickFolder(cwd.value)
    if (path && open.value && version === opening) cwd.value = path
  } catch (failure) {
    if (!open.value || version !== opening) return
    const input = cwdInput.value
    if (input) {
      input.setCustomValidity(messageOf(failure))
      input.reportValidity()
      input.setCustomValidity("")
    }
  } finally {
    browseBusy.value = false
  }
}

watch(open, (value) => {
  if (value) void openDialog()
}, {immediate: true})
</script>

<template>
  <AppDialog id="settings-dialog" labelledby="settings-heading" :open="open" @update:open="onOpenChange">
    <h2 id="settings-heading">Settings</h2>
    <p class="small muted settings-note">Defaults for new sessions. Existing sessions keep their own choices.</p>
    <form aria-describedby="settings-error" @submit.prevent="submit">
      <div class="fields settings-grid">
        <div class="field">Default provider <SelectMenu label="Default provider" ref="providerMenu" :autofocus="true" :options="providerOptions" :value="provider" @update:value="onProviderChange" /></div>
        <div class="field">Default model <SelectMenu label="Default model" :options="modelOptions" :value="model" @update:value="model = $event" /></div>
        <div class="field">Default effort <SelectMenu label="Default effort" :options="effortChoicesList" :value="effort" @update:value="effort = $event" /></div>
        <div class="field">Default permission mode <SelectMenu label="Default permission mode" :options="modeChoicesList" :value="mode" @update:value="mode = $event" /></div>
      </div>
      <div class="fields settings-folder">
        <label>Default folder <span class="row"><input ref="cwdInput" v-model="cwd" name="default_cwd" :readonly="cwdReadOnly"><button type="button" class="icon-button" data-browse :disabled="browseBusy" :data-busy="browseBusy ? '' : undefined" aria-label="Browse for a folder" title="Browse for a folder" @click="browse"><Icon name="folder" /><span v-if="browseBusy" class="spinner"></span></button></span></label>
      </div>
      <p class="small error result-note" id="settings-error" role="alert" :hidden="!error">{{ error }}</p>
      <div class="dialog-actions">
        <p class="small error" id="settings-warning" role="status" :hidden="!warningVisible">Runs every tool without asking.</p>
        <button type="button" data-close="settings-dialog" @click="dialogs.close('settings')">Cancel</button>
        <button ref="saveButton" type="submit" class="primary" id="save-settings" aria-label="Save" :disabled="busy || !model" :aria-busy="busy"><span>Save</span><span class="spinner" aria-hidden="true" :hidden="!busy"></span></button>
      </div>
    </form>
  </AppDialog>
</template>
