<script setup lang="ts">
import {computed, inject, ref, watch} from "vue"
import type {Connection} from "../api/types"
import {StoreKey, TransportKey} from "../store/types"
import AppDialog from "../ui/AppDialog.vue"
import {useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import {toast, toastError} from "../ui/toasts"
import AccountPanel from "./AccountPanel.vue"
import ConnectionList from "./ConnectionList.vue"
import KeyPanel from "./KeyPanel.vue"
import LoadingPanel from "./LoadingPanel.vue"
import {infoText, statusText, type PanelHost} from "./shared"
import {useScrollFade} from "./useScrollFade"

const api = inject(TransportKey)!
const store = inject(StoreKey)!
const dialogs = useDialogs()
const open = computed(() => dialogs.state.connections?.open === true)

const providers = ref<Connection[]>([])
const selected = ref("")
const collapsed = ref(true)
const loading = ref(false)
const problem = ref("")
const message = ref("")
const generation = ref(0)
const visited = ref<string[]>([])
const detail = ref<HTMLElement>()
const infoPop = ref<HTMLElement>()
const list = ref<InstanceType<typeof ConnectionList>>()
const standing: Record<string, string> = {}
useScrollFade(detail)

// Until the answer is here, the providers the app already knows stand in the list.
const kinds: Record<string, string> = {freemodels: "freerouter", codex: "codex", claude: "claude"}
const listed = computed<Connection[]>(() => !loading.value ? providers.value : store.state.providers.map(({id, label}) =>
  ({id, name: label ?? id, kind: kinds[id] ?? "key", ready: false, tiers: true})))
const current = computed(() => listed.value.find(({id}) => id === selected.value)
  ?? listed.value.find(({kind}) => kind === "freerouter") ?? listed.value[0])
const info = computed(() => current.value ? infoText(current.value) : "")
// One built panel per provider, so typing survives a look at another one.
const panels = computed(() => visited.value.flatMap((id) => providers.value.find((row) => row.id === id) ?? []))

function showCurrent() {
  const id = current.value?.id
  if (!id) return
  if (!visited.value.includes(id)) visited.value.push(id)
  message.value = standing[id] ?? ""
  infoPop.value?.hidePopover()
}
// Separate sources: a row update keeps the same id and must not clear the message.
watch([() => current.value?.id, generation], showCurrent)

async function update(row: Connection) {
  providers.value = providers.value.map((provider) => provider.id === row.id ? {...provider, ...row} : provider)
  await store.actions.loadProviders({refresh: true})
}

const hosts = new Map<string, PanelHost>()
function hostFor(id: string): PanelHost {
  let host = hosts.get(id)
  if (!host) hosts.set(id, host = {
    report: (text, failed = false) => {
      message.value = failed ? standing[id] ?? "" : text
      if (failed) toast("error", text)
    },
    standing: (text) => {
      standing[id] = text
      if (current.value?.id === id) message.value = text
    },
    update,
  })
  return host
}

let opening = 0
async function show() {
  const version = ++opening
  loading.value = !providers.value.length
  problem.value = ""
  try {
    const answer = await api.listConnections()
    if (version !== opening) return
    providers.value = answer.providers
    loading.value = false
    visited.value = []
    for (const id in standing) delete standing[id]
    generation.value++
  } catch (failure) {
    if (version !== opening) return
    loading.value = false
    if (!providers.value.length) problem.value = "Could not load. Close this window and open it again."
    return toastError(failure)
  }
}

watch(() => dialogs.state.connections?.payload, (payload) => {
  if (typeof payload === "string") selected.value = payload
}, {immediate: true})
// Each open() makes a new state object, so opening the shown dialog again reloads it.
watch(() => dialogs.state.connections, (state) => { if (state?.open) void show() }, {immediate: true})

function close() { dialogs.close("connections") }
function onOpenChange(value: boolean) { if (!value) close() }

defineExpose({reload: show})
</script>

<template>
  <AppDialog id="providers-page" size="large" label="Connections" :open="open" @update:open="onOpenChange">
    <div class="connections-head row spread">
      <h2>{{ current ? `Connections | ${current.name}` : "Connections" }}</h2>
      <button type="button" class="icon-button modal-close" aria-label="Close" title="Close" autofocus @click="close">
        <Icon name="close" />
      </button>
    </div>
    <p class="small muted" role="status" :hidden="!problem">{{ problem }}</p>
    <div class="connections-layout" :data-collapsed="collapsed ? '' : undefined">
      <div class="connections-side">
        <ConnectionList ref="list" :providers="listed" :current="current?.id ?? ''"
          @select="selected = $event" />
      </div>
      <div ref="detail" class="connections-detail" :aria-busy="loading">
        <LoadingPanel v-if="loading && current" :key="current.id" :provider="current" />
        <template v-for="provider in panels" :key="`${generation}:${provider.id}`">
          <AccountPanel v-if="provider.kind === 'codex' || provider.kind === 'claude'" v-show="provider.id === current?.id"
            :provider="provider" :host="hostFor(provider.id)" />
          <KeyPanel v-else v-show="provider.id === current?.id" :provider="provider" :host="hostFor(provider.id)" />
        </template>
      </div>
      <div class="connections-footer">
        <button type="button" class="connections-toggle" :aria-expanded="!collapsed"
          :title="collapsed ? 'Expand sections' : 'Collapse sections'" :aria-label="collapsed ? 'Expand sections' : 'Collapse sections'"
          @click="collapsed = !collapsed">
          <Icon name="chevron" />
        </button>
        <div class="connections-footer-end">
          <p class="small result-note connections-message" role="status" :hidden="!message">{{ message }}</p>
          <span class="connections-info" :hidden="!info">
            <button type="button" class="icon-button" popovertarget="connections-info-pop" title="About this connection"
              aria-label="About this connection"><Icon name="info" /></button>
            <div id="connections-info-pop" ref="infoPop" class="connections-info-pop small" popover>{{ info }}</div>
          </span>
          <span class="connections-status">
            <span v-if="current" class="connections-badge small" :data-ready="current.ready ? '' : undefined"><span v-if="loading" class="skeleton-value" /><template v-else>{{ statusText(current) }}</template></span>
          </span>
        </div>
      </div>
    </div>
  </AppDialog>
</template>
