<script setup lang="ts">
import {computed, inject, ref, useId} from "vue"
import type {Connection, ConnectionFields, ModelUpdates} from "../api/types"
import {TransportKey} from "../store/types"
import Icon from "../ui/Icon.vue"
import SecretField from "../ui/SecretField.vue"
import {toastError} from "../ui/toasts"
import TierFields from "./TierFields.vue"
import ToolButton from "./ToolButton.vue"
import {NO_CATALOG, PICKERS, reported, useCatalogRefresh, useConnectionTest, type PanelHost} from "./shared"
import {useTiers} from "./useTiers"

// URL, key and (where the provider has them) tier models of a router, API provider or FreeRouter.
const props = defineProps<{provider: Connection; host: PanelHost}>()
const api = inject(TransportKey)!
const {provider, host} = props // built once: a later row change only moves the badge
const id = useId()
const freeRouter = provider.kind === "freerouter"
const picker = PICKERS.includes(provider.id)
const tiers = provider.tiers ? useTiers(provider) : null
// Without tier models the provider runs Claude's own models, whose windows Claude Code knows.
const windowed = Boolean(tiers && (provider.window != null || provider.id === "anthropic"))

const url = ref("")
const windowSize = ref("")
const key = ref("")
const saved = ref({url: "", window: ""})
const hasKey = ref(false)
const modelsNote = ref("")
const loadingCatalog = ref(false)
const saveButton = ref<InstanceType<typeof ToolButton>>()
const urlInput = ref<HTMLInputElement>()
const secret = ref<InstanceType<typeof SecretField>>()

// Save shows only after a change.
const saveHidden = computed(() => !(tiers?.dirty || key.value !== ""
  || url.value !== saved.value.url || windowSize.value !== saved.value.window))

function sync(row: Connection) {
  hasKey.value = Boolean(row.has_key)
  url.value = row.url ?? ""
  windowSize.value = String(row.window ?? "")
  saved.value = {url: url.value, window: windowSize.value}
  tiers?.fill(row)
}

function apply(data: ModelUpdates) {
  tiers?.suggest(data)
  tiers?.recommend(data.updates)
  host.standing(data.checked === false ? NO_CATALOG[provider.id] ?? "" : "")
}
const test = useConnectionTest(api, provider, host)
const refresh = useCatalogRefresh(api, provider, host, apply)

async function loadModels(row: Connection) {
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
  if (saveHidden.value) return
  if (!urlInput.value?.checkValidity()) {
    host.report("Enter a URL, for example https://api.example.com/endpoint.", true)
    urlInput.value?.focus()
    return
  }
  void saveButton.value?.run()
}

function saveWork() {
  const body: ConnectionFields = {url: url.value.trim(), ...(tiers?.values() ?? {})}
  if (key.value) body.key = key.value // an empty field is never sent, so the saved key stays until replaced
  const size = String(windowSize.value).trim()
  if (tiers && size) body.window = Number(size)
  return change(() => api.saveConnection(provider.id, body), "Saved. New sessions use it.")
}

const removal = {
  title: `Remove the ${provider.name} key?`,
  text: (freeRouter ? "FreeRouter sessions stop working until a key is saved again. " : "")
    + (provider.tiers ? "The URL, tier models and window go back to the defaults." : "The URL goes back to the default."),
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
      <h4>Connection</h4>
      <div class="connections-fields" :class="{pair: picker}">
        <div class="connections-field">
          <label class="connections-label" :for="`${id}-url`">URL</label>
          <input :id="`${id}-url`" ref="urlInput" v-model="url" type="url" name="url" placeholder="https://" required
            autocomplete="off" spellcheck="false" :aria-describedby="`${id}-url-hint`">
          <span :id="`${id}-url-hint`" class="connections-hint small muted">{{ freeRouter
            ? "The address of your FreeRouter. Plain HTTP sends the key unencrypted."
            : provider.kind === "router" ? "Router address. Plain HTTP sends the key unencrypted." : "Base URL requests are sent to." }}</span>
        </div>
        <div v-if="windowed" class="connections-field">
          <label class="connections-label" :for="`${id}-window`">Context window</label>
          <input :id="`${id}-window`" v-model="windowSize" type="text" name="window" inputmode="numeric" autocomplete="off"
            spellcheck="false" :aria-describedby="`${id}-window-hint`">
          <span :id="`${id}-window-hint`" class="connections-hint small muted">In tokens. Leave blank to keep the default.</span>
        </div>
        <SecretField ref="secret" v-model="key" :class="{wide: picker}" name="key" :label="freeRouter ? 'Client key' : 'API key'"
          :placeholder="hasKey ? 'Saved — type to replace' : ''" :hint="freeRouter
            ? 'Create one on FreeRouter\'s Keys page. Stored on this PC and never shown again.'
            : 'Stored on this PC and never shown again.'" />
      </div>
      <div class="connections-toolbar">
        <span class="connections-group">
          <ToolButton ref="saveButton" submit class="primary" label="Save" icon="check" :work="saveWork" :hidden="saveHidden" @done="changed" />
        </span>
        <span class="connections-group">
          <ToolButton class="secondary" label="Test connection" icon="pulse" :title="test.title" :busy="test.busy.value" :work="test.work" />
          <a v-if="freeRouter" class="secondary icon-button connections-button" :href="saved.url" target="_blank" rel="noopener"
            title="Open FreeRouter in a new tab" aria-label="Open FreeRouter in a new tab"><Icon name="external" /></a>
          <ToolButton v-if="tiers && picker" class="secondary" label="Refresh models: check the model catalog again" icon="retry"
            :busy="loadingCatalog" :work="refresh" />
          <ToolButton class="secondary error" label="Remove key" icon="trash" :hidden="!hasKey" :confirm="removal" :work="removeWork" @done="changed" />
        </span>
      </div>
    </section>
    <section v-if="tiers" class="connections-section no-rule">
      <h4>Tier models</h4>
      <p class="connections-hint small muted">The model each tier uses in {{ provider.id === "openai" ? "bridge" : "Claude" }} sessions.</p>
      <p class="connections-hint small muted" :hidden="!modelsNote">{{ modelsNote }}</p>
      <TierFields :tiers="tiers" />
    </section>
  </form>
</template>
