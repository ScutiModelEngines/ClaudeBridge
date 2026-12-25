<script setup lang="ts">
import {computed, inject, onBeforeUnmount, ref} from "vue"
import type {Connection, ModelUpdates} from "../api/types"
import {TransportKey} from "../store/types"
import DefaultModelField from "./DefaultModelField.vue"
import TierFields from "./TierFields.vue"
import ToolButton from "./ToolButton.vue"
import {NO_CATALOG, reported, useCatalogRefresh, useConnectionTest, type PanelHost} from "./shared"
import {useDefaultModel} from "./useDefaultModel"
import {useTiers} from "./useTiers"

const LOGIN_POLL_MS = 2000

const props = defineProps<{provider: Connection; host: PanelHost}>()
const api = inject(TransportKey)!
const {provider, host} = props // built once: a later row change only moves the badge
const codex = provider.kind === "codex"
const signInLabel = !codex || provider.ready ? "Sign in again" : "Sign in with ChatGPT"

const tiers = useTiers(provider)
tiers.suggest(provider)
const defaultModel = useDefaultModel(provider)
const dirty = computed(() => tiers.dirty || defaultModel.dirty)
const signingIn = ref(false)
const saveButton = ref<InstanceType<typeof ToolButton>>()

function apply(data: ModelUpdates) {
  tiers.suggest(data.models?.length ? data : provider)
  tiers.recommend(data.updates)
  host.standing(data.checked === false ? NO_CATALOG[provider.id] ?? "" : "")
}
api.modelUpdates(provider.id).then(apply, () => {})
const test = useConnectionTest(api, provider, host)
const refresh = useCatalogRefresh(api, provider, host, apply)

let alive = true
onBeforeUnmount(() => { alive = false })

// The sign-in happens in the browser tab Codex opens: ask until the bridge has the login, or Codex has ended.
async function waitForLogin() {
  host.report("Finish the sign-in in the browser tab that opened.")
  let row: Connection | undefined
  do {
    await new Promise((resolve) => setTimeout(resolve, LOGIN_POLL_MS))
    if (!alive) return undefined
    row = (await api.listConnections()).providers.find(({id}) => id === "codex")
  } while (row?.signing_in)
  if (row) await host.update(row)
  if (!row?.ready) throw new Error("Sign-in did not finish.")
  return "Signed in."
}

const signIn = () => reported(host, "", async () => {
  if (codex) {
    await api.codexLogin()
    return waitForLogin()
  }
  await api.claudeLogin()
  return "Finish the sign-in in the terminal tab that opened."
})

function save() {
  if (dirty.value) void saveButton.value?.run()
}
const saveWork = () => reported(host, "", async () => {
  const row = await api.saveConnection(provider.id, {...tiers.values(), model: defaultModel.value.trim()})
  tiers.fill(row)
  defaultModel.fill(row)
  await host.update(row)
  return "Saved. New sessions use these models."
})

function revert() {
  tiers.revert()
  defaultModel.revert()
}

if (codex && provider.signing_in) {
  signingIn.value = true
  reported(host, "", waitForLogin).catch(() => {}).finally(() => { signingIn.value = false })
}
</script>

<template>
  <form class="connections-card" novalidate @submit.prevent="save">
    <section class="connections-section">
      <h4>Models</h4>
      <DefaultModelField v-model="defaultModel.value" :models="tiers.models" />
      <TierFields :tiers="tiers" />
      <div class="connections-toolbar">
        <span class="connections-group">
          <ToolButton ref="saveButton" submit label="Save models" icon="check" :class="codex && !provider.ready ? 'secondary' : 'primary'"
            :work="saveWork" :hidden="!dirty" />
          <ToolButton class="secondary" label="Revert the models" icon="undo" leaves :hidden="!dirty" :work="revert" />
        </span>
        <span class="connections-group">
          <ToolButton :class="codex && !provider.ready ? 'primary' : 'secondary'" :label="signInLabel" icon="key"
            :title="codex ? undefined : 'Opens a terminal tab that runs claude /login.'" :busy="signingIn" :work="signIn" />
          <ToolButton class="secondary" label="Test connection" icon="pulse" :title="test.title" :busy="test.busy.value" :work="test.work" />
        </span>
        <span class="connections-group">
          <ToolButton class="secondary" label="Refresh models: check the model catalog again" icon="retry" :work="refresh" />
        </span>
      </div>
    </section>
  </form>
</template>
