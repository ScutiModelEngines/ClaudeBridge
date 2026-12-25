<script setup lang="ts">
import {computed, inject, ref, useId} from "vue"
import type {Connection, ConnectionFields, ModelUpdates} from "../api/types"
import {TransportKey} from "../store/types"
import Icon from "../ui/Icon.vue"
import SecretField from "../ui/SecretField.vue"
import {toastError} from "../ui/toasts"
import DefaultModelField from "./DefaultModelField.vue"
import TierFields from "./TierFields.vue"
import ToolButton from "./ToolButton.vue"
import {NO_CATALOG, PICKERS, reported, useCatalogRefresh, useConnectionTest, type PanelHost} from "./shared"
import {useDefaultModel} from "./useDefaultModel"
import {useTiers} from "./useTiers"

const props = defineProps<{provider: Connection; host: PanelHost}>()
const api = inject(TransportKey)!
const {provider, host} = props // built once: a later row change only moves the badge
const id = useId()
const freeRouter = provider.kind === "freerouter"
const picker = PICKERS.includes(provider.id)
const tiers = provider.tiers ? useTiers(provider) : null
const defaultModel = useDefaultModel(provider)
const freeModels = ref<string[]>([])

const url = ref("")
const windowSize = ref("")
const key = ref("")
const saved = ref({url: "", window: ""})
const hasKey = ref(false)
const modelsNote = ref("")
const loadingCatalog = ref(false)
const modelsSave = ref<InstanceType<typeof ToolButton>>()
const connectionSave = ref<InstanceType<typeof ToolButton>>()
const urlInput = ref<HTMLInputElement>()
const secret = ref<InstanceType<typeof SecretField>>()

// Each section shows its own Save once it is edited; either one saves the whole form.
const modelsDirty = computed(() => Boolean(tiers?.dirty || defaultModel.dirty))
const connectionDirty = computed(() => key.value !== "" || url.value !== saved.value.url || windowSize.value !== saved.value.window)

function sync(row: Connection) {
  hasKey.value = Boolean(row.has_key)
  url.value = row.url ?? ""
  windowSize.value = String(row.window ?? "")
  saved.value = {url: url.value, window: windowSize.value}
  tiers?.fill(row)
  defaultModel.fill(row)
}

function apply(data: ModelUpdates) {
  tiers?.suggest(data)
  tiers?.recommend(data.updates)
  host.standing(data.checked === false ? NO_CATALOG[provider.id] ?? "" : "")
}
const test = useConnectionTest(api, provider, host)
const refresh = useCatalogRefresh(api, provider, host, apply)

async function loadModels(row: Connection) {
  if (freeRouter) {
    const list = (await api.listProviders().catch(() => [])).find(({id}) => id === "freemodels")
    freeModels.value = Object.keys(list?.model_labels ?? {})
    return
  }
  if (!tiers) return
  if (picker) {
    loadingCatalog.value = true
    try {
      apply(await api.modelUpdates(provider.id))
    } catch (failure) {
      toastError(failure)
    } finally {
      loadingCatalog.value = false
    }
    return
  }
  if (!row.has_key) return
  modelsNote.value = "Reading the model list…"
  try {
    const {models} = await api.listModels(provider.id)
    tiers.suggest(models)
    modelsNote.value = models.length ? models.length + " models to choose from: start typing in a tier field." : ""
  } catch (failure) {
    modelsNote.value = "No model list. Type the model ids yourself."
    toastError(failure)
  }
}

let latest = provider
const change = (action: () => Promise<Connection | undefined>, done: string) => reported(host, "", async () => {
  const row = await action()
  if (!row) return undefined
  key.value = ""
  secret.value?.hide()
  sync(latest = row)
  await host.update(row)
  return done
})
async function changed() {
  await loadModels(latest)
  if (freeRouter && latest.ready) await test.auto()
}

function save() {
  if (!modelsDirty.value && !connectionDirty.value) return
  if (!urlInput.value?.checkValidity()) {
    host.report("Enter a URL, for example https://api.example.com/endpoint.", true)
    urlInput.value?.focus()
    return
  }
  void (connectionDirty.value ? connectionSave : modelsSave).value?.run()
}

function saveWork() {
  const body: ConnectionFields = {url: url.value.trim(), model: defaultModel.value.trim(), ...(tiers?.values() ?? {})}
  if (key.value) body.key = key.value // an empty field is never sent, so the saved key stays until replaced
  const size = String(windowSize.value).trim()
  body.window = size ? Number(size) : null // empty: back to the default
  return change(() => api.saveConnection(provider.id, body), "Saved. New sessions use it.")
}

const removal = {
  title: `Remove the ${provider.name} key?`,
  text: (freeRouter ? "FreeRouter sessions stop working until a key is saved again. " : "")
    + (provider.tiers ? "The URL, tier models, default model and context window go back to the defaults." : "The URL, default model and context window go back to the defaults."),
  label: "Remove key",
}
const removeWork = () => change(async () => {
  await api.deleteConnection(provider.id)
  return (await api.listConnections()).providers.find((row) => row.id === provider.id)
}, "Key removed.")

sync(provider)
void loadModels(provider)
if (freeRouter && provider.ready) void test.auto()
</script>

<template>
  <form class="connections-card" novalidate @submit.prevent="save">
    <section class="connections-section">
      <h4>Models</h4>
      <DefaultModelField v-model="defaultModel.value" :models="tiers?.models ?? freeModels" />
      <TierFields v-if="tiers" :tiers="tiers" />
      <p class="connections-hint small muted" :hidden="!modelsNote">{{ modelsNote }}</p>
      <div class="connections-toolbar">
        <span class="connections-group">
          <ToolButton ref="modelsSave" submit class="primary" label="Save" icon="check" :work="saveWork" :hidden="!modelsDirty" @done="changed" />
        </span>
        <span class="connections-group">
          <ToolButton v-if="tiers && picker" class="secondary" label="Refresh models: check the model catalog again" icon="retry"
            :busy="loadingCatalog" :work="refresh" />
        </span>
      </div>
    </section>
    <section class="connections-section">
      <h4>Connection</h4>
      <div class="connections-fields">
        <div class="connections-field wide">
          <label class="connections-label" :for="`${id}-url`">URL</label>
          <input :id="`${id}-url`" ref="urlInput" v-model="url" type="url" name="url" placeholder="https://" required
            autocomplete="off" spellcheck="false" :aria-describedby="freeRouter ? `${id}-url-hint` : undefined">
          <span v-if="freeRouter" :id="`${id}-url-hint`" class="connections-hint small muted">Plain HTTP sends the key unencrypted.</span>
        </div>
        <div class="connections-field">
          <label class="connections-label" :for="`${id}-window`">Context window</label>
          <input :id="`${id}-window`" v-model="windowSize" type="text" name="window" inputmode="numeric" autocomplete="off"
            spellcheck="false" :aria-describedby="`${id}-window-hint`">
          <span :id="`${id}-window-hint`" class="connections-hint small muted">In tokens. Leave blank for the default.</span>
        </div>
        <SecretField ref="secret" v-model="key" name="key" label="API key" :placeholder="hasKey ? 'Saved — type to replace' : ''"
          :hint="freeRouter ? 'Create one on FreeRouter\'s Keys page. Stored on this PC only.' : 'Stored on this PC and never shown again.'" />
      </div>
      <div class="connections-toolbar">
        <span class="connections-group">
          <ToolButton ref="connectionSave" submit class="primary" label="Save" icon="check" :work="saveWork" :hidden="!connectionDirty" @done="changed" />
        </span>
        <span class="connections-group">
          <ToolButton class="secondary" label="Test connection" icon="pulse" :title="test.title" :busy="test.busy.value" :work="test.work" />
          <a v-if="freeRouter" class="secondary icon-button connections-button" :href="saved.url" target="_blank" rel="noopener"
            title="Open FreeRouter in a new tab" aria-label="Open FreeRouter in a new tab"><Icon name="external" /></a>
          <ToolButton class="secondary error" label="Remove key" icon="trash" :hidden="!hasKey" :confirm="removal" :work="removeWork" @done="changed" />
        </span>
      </div>
    </section>
  </form>
</template>
