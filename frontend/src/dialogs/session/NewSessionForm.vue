<script setup lang="ts">
import {computed, inject, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch} from "vue"
import type {ProviderRow, SessionFields, SessionRow, Settings, Transport} from "../../api/types"
import type {Store} from "../../store/types"
import {StoreKey, TransportKey} from "../../store/types"
import {AUTO, autoChoice, availableModels, choose, providerChoices, type Choice} from "../../lib/choices"
import {effortMark, effortOptions, modeLabels, titleCase} from "../../lib/labels"
import {useDialogs} from "../../ui/dialogs"
import SelectMenu from "../../ui/SelectMenu.vue"
import Icon from "../../ui/Icon.vue"
import {toast, toastError} from "../../ui/toasts"
import {chooseFolder} from "../folder/choose-folder"
import {recentFolders, rememberFolder} from "../folder/recent-folders"
import RecentFoldersButton from "../folder/RecentFoldersButton.vue"
import {chooseSandbox, isSandbox} from "../sandbox/choose-sandbox"
import HistoryList from "./HistoryList.vue"
import TestButton from "./TestButton.vue"
import {cache, NO_FREE_MODEL, sessionLoaded, startChoice, type SessionChoice} from "./new-session"
import ProjectProfileForm from "./ProjectProfileForm.vue"

// One form, two hosts: the dialog, and the welcome screen (`inline`) while no session exists.
// The form loads its lists when it mounts, so a host mounts it afresh each time it is shown.
const props = defineProps<{inline?: boolean; folder?: string; resume?: boolean}>()
// `start` comes before the session exists: an inline host must stay mounted until `created` or `failed`.
const emit = defineEmits<{start: []; created: [session: SessionRow]; failed: []}>()

const store = inject(StoreKey) as Store
const api = inject(TransportKey) as Transport
const dialogs = useDialogs()

const mode = ref<"new" | "resume">(props.resume ? "resume" : "new")
const providers = ref<readonly ProviderRow[]>([])
const chosen = reactive<SessionChoice>({provider: "", model: "", effort: "", permission_mode: ""})
const providerOptions = ref<Choice[]>([])
const modelOptions = ref<Choice[]>([])
const tierModel = ref("") // what an Auto session starts on, until its first request
const effortList = ref<Choice[]>([])
const modeList = ref<Choice[]>([])
const cwd = ref("")
const cwdReadOnly = ref(true)
const cwdInvalid = ref(false)
const busy = ref(true)
const creating = ref(false)
const opening = ref<string>()
const slow = ref(false)
const browseBusy = ref(false)
const cwdInput = ref<HTMLInputElement>()
const startButton = ref<HTMLButtonElement>()
let alive = true

const hasModel = computed(() => modelOptions.value.some((option) => option.value === chosen.model && !option.disabled))
const noFreeModel = computed(() => chosen.provider === "freemodels" && modelOptions.value.length > 0
  && modelOptions.value.every((option) => option.disabled))
watch(noFreeModel, (none) => { if (none) toast("warning", NO_FREE_MODEL) })

// What the person has chosen themselves. A project profile fills only what they have not touched, so
// picking a folder never overwrites a provider or model they already set here.
const explicit = reactive<{provider: boolean; model: boolean; effort: boolean; auto: boolean}>({provider: false, model: false, effort: false, auto: false})
const profileChoice = computed(() => ({
  provider: explicit.provider ? chosen.provider : undefined,
  model: explicit.model ? chosen.model : undefined,
  effort: explicit.effort ? chosen.effort : undefined,
  auto: chosen.model === AUTO && explicit.model,
}))

function syncModels(selected?: string) {
  const next = availableModels(providers.value, chosen.provider, selected === AUTO ? undefined : selected)
  const auto = autoChoice(providers.value, chosen.provider).map((choice) => ({...choice, disabled: !next.value}))
  modelOptions.value = [...auto, ...next.options]
  tierModel.value = next.value
  chosen.model = selected === AUTO && auto.length && next.value ? AUTO : next.value
}
function onProvider(value: string) {
  explicit.provider = true
  chosen.provider = value
  explicit.model = false // the model follows a new provider until it is chosen for that one
  syncModels()
}
function onModel(value: string) {
  explicit.model = true
  chosen.model = value
}

// A saved profile fills the fields the person has not chosen; an explicit choice always stays.
// Nothing here becomes "explicit": the next folder's profile may still replace it.
function applyProfile(profile: {provider?: string | null; model?: string | null; effort?: string | null; auto?: boolean | null}) {
  if (!profile.provider || explicit.provider) return
  if (profile.provider && providers.value.some((row) => row.id === profile.provider)) {
    chosen.provider = profile.provider
    providerOptions.value = providerChoices(providers.value, chosen.provider)
  }
  if (!explicit.model && profile.model) {
    chosen.model = profile.model
    syncModels(profile.model === "auto" ? AUTO : profile.model)
  } else {
    syncModels()
  }
  if (!explicit.effort && profile.effort) chosen.effort = choose(effortList.value, profile.effort)
  if (!explicit.auto && typeof profile.auto === "boolean") {
    chosen.model = profile.auto ? AUTO : chosen.model
    syncModels()
  }
}

function fill(defaults: Settings, list: readonly ProviderRow[], keep?: Partial<SessionChoice>) {
  const current = props.inline || store.state.activeId === null ? undefined : store.state.byId[store.state.activeId]?.meta
  const start = startChoice(defaults, list, current as Partial<SessionChoice> | undefined, keep)
  providers.value = list
  providerOptions.value = providerChoices(list, start.provider)
  chosen.provider = choose(providerOptions.value, start.provider)
  syncModels(start.model || undefined)
  effortList.value = effortOptions.map((value) => ({value, label: titleCase(value), mark: effortMark(value)}))
  modeList.value = Object.entries(modeLabels).map(([value, label]) => ({value, label, mark: "m-" + value}))
  chosen.effort = choose(effortList.value, start.effort)
  chosen.permission_mode = choose(modeList.value, start.permission_mode)
  if (!keep) cwd.value = props.folder ?? (recentFolders.value[0] || defaults.default_cwd || "")
}

async function load() {
  dialogs.close("environment")
  const cached = cache.defaults && store.state.providers.length ? store.state.providers : null
  if (cached) {
    fill(cache.defaults as Settings, cached)
    cwdReadOnly.value = false
    busy.value = false
  }
  try {
    const [defaults, list] = await Promise.all([api.getSettings(), store.actions.loadProviders({refresh: true})])
    if (!alive) return
    cache.defaults = defaults
    recentFolders.value = defaults.recent_folders ?? []
    if (!cached) fill(defaults, list)
    else if (JSON.stringify(list) !== JSON.stringify(providers.value)) fill(defaults, list, {...chosen})
  } catch (failure) {
    if (!cached && alive) toastError(failure)
  } finally {
    cwdReadOnly.value = false
    if (!creating.value) busy.value = false
  }
}
onMounted(load)
onBeforeUnmount(() => { alive = false })

// Saved at once: the next form starts on it, also when this one is cancelled.
function useFolder(folder: string) {
  cwd.value = folder
  cwdInvalid.value = false
  if (folder) rememberFolder(api, folder).catch(toastError)
}
// A typed path may be wrong or half done: starting the session reports that.
function onTyped() {
  const folder = cwd.value.trim()
  if (folder) rememberFolder(api, folder).catch(() => {})
}

// The browser cannot read a folder path, so the bridge opens the Windows folder dialog or lists its folders.
async function browse() {
  if (browseBusy.value) return
  browseBusy.value = true
  try {
    const path = await chooseFolder(api, cwd.value)
    if (path && alive) useFolder(path)
  } catch (failure) {
    if (alive) toastError(failure)
  } finally {
    browseBusy.value = false
  }
}

async function pickSandbox() {
  const folder = await chooseSandbox(cwd.value)
  if (folder === null || !alive) return
  useFolder(folder || recentFolders.value.find((each) => !isSandbox(each)) || cache.defaults?.default_cwd || "")
}

// A resumed conversation brings its own folder and settings: the server reads them from the conversation.
async function submit(resume?: string) {
  if (creating.value || (busy.value && !resume)) return // a saved conversation does not wait for the lists of the form
  const values: SessionFields = resume ? {resume} : {cwd: cwd.value.trim(), ...chosen,
    ...(chosen.model === AUTO ? {model: tierModel.value, auto: true} : {})}
  if (!resume && (!values.cwd || !hasModel.value)) {
    if (!values.cwd) {
      toast("error", "Enter a folder path.")
      cwdInvalid.value = true
      cwdInput.value?.focus()
    }
    return
  }
  const inline = props.inline
  creating.value = true
  opening.value = resume
  busy.value = true
  emit("start")
  const slowTimer = inline ? setTimeout(() => { slow.value = true }, 460) : undefined // as soon as the card is off
  try {
    const session = await store.actions.createSession(values)
    if (values.cwd) rememberFolder(api, values.cwd).catch(() => {}) // the session has started already
    if (inline) await sessionLoaded(store, session.id)
    emit("created", session)
  } catch (failure) {
    toastError(failure)
    emit("failed")
  } finally {
    clearTimeout(slowTimer)
    slow.value = false
    creating.value = false
    opening.value = undefined
    busy.value = false
    await nextTick()
    if (alive && document.activeElement === document.body) startButton.value?.focus()
  }
}
</script>

<template>
  <form id="new-form" :data-mode="mode" @submit.prevent="submit()">
    <div class="mode-switch" role="group" aria-label="Session type">
      <button type="button" data-mode="new" :aria-pressed="mode === 'new'" @click="mode = 'new'">New session</button>
      <button type="button" data-mode="resume" :aria-pressed="mode === 'resume'" :autofocus="resume" @click="mode = 'resume'">Continue a conversation</button>
    </div>
    <HistoryList :busy="creating" :opening="opening" @resume="submit($event)" />
    <div class="fields">
      <div class="folder-field field">Folder <span class="row"><input ref="cwdInput" v-model="cwd" name="cwd" aria-label="Folder" required autofocus
        :aria-invalid="cwdInvalid || undefined" :readonly="cwdReadOnly" @input="cwdInvalid = false" @change="onTyped"><RecentFoldersButton :value="cwd" :anchor="cwdInput" @choose="useFolder" /><button
        type="button" class="icon-button" data-browse :disabled="browseBusy" :data-busy="browseBusy ? '' : undefined"
        aria-label="Browse for a folder" title="Browse for a folder" @click="browse"><Icon name="folder" /><span v-if="browseBusy" class="spinner"></span></button><button
        type="button" class="icon-button" data-sandbox aria-label="Run over SSH" title="Run on a Forge sandbox or another server over SSH" @click="pickSandbox"><Icon name="sandbox" /></button></span></div>
      <div class="folder-field field">Provider <span class="row"><span style="flex: 1; min-width: 0"><SelectMenu label="Provider" :options="providerOptions" :value="chosen.provider" @update:value="onProvider" /></span><TestButton kind="provider" :provider="chosen.provider" /></span></div>
      <div class="folder-field field">Model <span class="row"><span style="flex: 1; min-width: 0"><SelectMenu label="Model" aria-describedby="new-error" :options="modelOptions" :value="chosen.model" @update:value="chosen.model = $event" /></span><TestButton kind="model" :provider="chosen.provider" :model="chosen.model === AUTO ? tierModel : chosen.model" /></span></div>
      <div class="field">Effort <SelectMenu label="Effort" :options="effortList" :value="chosen.effort" @update:value="chosen.effort = $event" /></div>
      <div class="field">Permission mode <SelectMenu label="Permission mode" :options="modeList" :value="chosen.permission_mode" @update:value="chosen.permission_mode = $event" /></div>
      <ProjectProfileForm :folder="cwd" :choice="profileChoice" @applied="applyProfile" />
    </div>
    <span class="sr-only" id="new-error">{{ noFreeModel ? NO_FREE_MODEL : "" }}</span>
    <div class="dialog-actions">
      <button type="button" data-close="new-session" :disabled="creating" @click="dialogs.close('new-session')">Cancel</button>
      <button ref="startButton" type="submit" class="primary" id="start-session" :title="noFreeModel ? NO_FREE_MODEL : undefined" :disabled="busy || !hasModel" :aria-busy="busy"><span>Start session</span><span class="spinner" aria-hidden="true" :hidden="!busy"></span></button>
    </div>
  </form>
  <Teleport to="body">
    <div v-if="slow" class="slow-toast row" id="slow-toast" role="status"><span class="spinner" aria-hidden="true"></span><span>Loading your session. This might take a while.</span></div>
  </Teleport>
</template>
