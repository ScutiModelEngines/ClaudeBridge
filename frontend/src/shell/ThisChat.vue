<script setup lang="ts">
import {computed, inject, ref} from "vue"
import {StoreKey} from "../store/types"
import {useDialogs} from "../ui/dialogs"
import Icon from "../ui/Icon.vue"
import {alertSettings} from "../app/alert-settings"
import {chatActions} from "./workspace-actions"
import SelectMenu from "../ui/SelectMenu.vue"
import {toastError} from "../ui/toasts"
import {press} from "../ui/usePress"
import {folderName} from "./layout"
import {isNewChatId} from "./new-chats"
import {hintFor} from "./shortcuts"
import {useSidePanel} from "./panel-state"

defineProps<{searchOpen?: boolean}>()
const emit = defineEmits<{"search-chat": []}>()

const THRESHOLDS = [30, 35, 40, 45, 50, 55, 60, 65, 70, 75, 80, 85, 90, 95, 100, 0]
const options = THRESHOLDS.map((value) => ({value: String(value), label: value ? `At ${value}%` : "Off"}))
const FILES = [["instructions", "Instruction files"], ["memory_files", "Memory files"], ["tools", "Tools and skills"]] as const

const store = inject(StoreKey)!
const dialogs = useDialogs()
const {chatOpen, toggleChat} = useSidePanel()
const session = computed(() => store.state.byId[store.state.activeId ?? ""])
const started = computed(() => !isNewChatId(store.state.activeId, store.state))
const settings = alertSettings()
const muted = computed(() => Boolean(settings.state.muted[store.state.activeId ?? ""]))
function toggleMuted() {
  const id = store.state.activeId ?? ""
  const next = {...settings.state.muted}
  if (next[id]) delete next[id]
  else next[id] = true
  if (!settings.saveAlerts({...settings.snapshot(), muted: next})) toastError(new Error("Could not save the mute setting. Try again."))
}
const context = computed(() => session.value?.context.window ? session.value.context : undefined)
const percent = computed(() => Math.max(0, Math.min(100, context.value?.percent ?? 0)))
const parts = computed(() => (context.value?.categories ?? [])
  .map(({name, tokens, percent}) => ({name, tokens, percent, key: name.trim().toLowerCase()}))
  .filter(({key}) => key !== "available" && key !== "free space"))
const files = computed(() => FILES.flatMap(([key, label]) => {
  const list = session.value?.context[key]
  return Array.isArray(list) && list.length ? [{label, list: list.map(String)}] : []
}))
const kilo = (tokens: number) => `${Number((tokens / 1000).toFixed(1))}k`
const threshold = computed(() => {
  const value: unknown = session.value?.meta.auto_compact
  return typeof value === "number" ? value : 85
})
const help = computed(() => threshold.value ? `Summarizes older messages at ${threshold.value}% usage.`
  : "Bridge-triggered compaction is off; Claude Code may still compact by itself.")
const compacted = computed(() => {
  const at = context.value?.compacted_at
  if (typeof at !== "number") return ""
  const minutes = Math.max(0, Math.floor((Date.now() / 1000 - at) / 60))
  return minutes ? `${minutes} min ago` : "just now"
})

async function attempt(work: () => Promise<unknown>) {
  try { await work() } catch (failure) { toastError(failure) }
}
const compactButton = ref<HTMLButtonElement>()
const compactLabel = ref<HTMLElement>()
async function compact() {
  const result = await press(compactButton.value!, () => store.actions.add("/compact", [], true),
    {lazy: true, loading: "Compacting", done: "Requested", fail: "Failed", label: compactLabel.value})
  if (result && !result.ok) toastError(result.error)
}
const folderBusy = ref(false)
async function changeFolder() {
  folderBusy.value = true
  await attempt(store.actions.setFolder)
  folderBusy.value = false
}
</script>

<template>
  <section v-if="session && started" class="this-chat" :data-open="chatOpen" aria-label="This chat">
    <button type="button" class="this-chat-head" :aria-expanded="chatOpen" aria-controls="this-chat-body" @click="toggleChat()">
      <span>This chat</span><span class="this-chat-percent">{{ context ? `${context.percent}% used` : "" }}</span><Icon name="chevron" />
    </button>
    <div class="context-meter" role="meter" aria-label="Context used" aria-valuemin="0" aria-valuemax="100" :aria-valuenow="percent"
      :title="context ? `${kilo(context.used)} of ${kilo(context.window)} tokens used` : 'No data yet'">
      <span v-for="part in parts" :key="part.name" :data-category="part.key" :style="{'--share': Math.max(0, Math.min(100, part.percent)) + '%'}" />
    </div>
    <div class="fold" id="this-chat-body" :data-shut="!chatOpen">
      <div :inert="!chatOpen">
        <ul v-if="parts.length" class="context-parts" aria-label="Context breakdown">
          <li v-for="part in parts" :key="part.name" :data-category="part.key"><i aria-hidden="true" /><span>{{ part.name }}</span><span class="number">{{ kilo(part.tokens) }}</span></li>
        </ul>
        <div class="compact-line" :title="help">
          <span>Auto-compact</span>
          <SelectMenu label="Auto-compact" :options="options" :value="String(threshold)" @update:value="attempt(() => store.actions.setAutoCompact(Number($event)))" />
        </div>
        <div class="this-chat-actions">
          <button ref="compactButton" type="button" id="compact-now" @click="compact"><Icon name="retry" /><span ref="compactLabel">Compact now</span><small v-if="compacted" class="muted">{{ compacted }}</small></button>
          <button type="button" id="chat-search-button" :title="`Search this chat (${hintFor('chat-search')})`" aria-controls="chat-search" :aria-expanded="searchOpen === true" @click="emit('search-chat')"><Icon name="search" />Search this chat</button>
          <button v-for="action in chatActions" :key="action.id" type="button" @click="action.run">
            <Icon :name="action.icon" />{{ action.label }}
          </button>
          <button type="button" id="share-button" @click="dialogs.open('share')"><Icon name="share" />Share</button>
          <button type="button" id="mute-alerts" :aria-pressed="muted" @click="toggleMuted"><Icon :name="muted ? 'speaker' : 'bell'" /><span>{{ muted ? "Unmute alerts" : "Mute alerts" }}</span><small class="muted">{{ muted ? "on" : "off" }}</small></button>
          <button type="button" id="change-folder" :title="session.meta.cwd" :disabled="folderBusy" :aria-busy="folderBusy" @click="changeFolder">
            <span v-if="folderBusy" class="spinner" aria-hidden="true" /><Icon v-else name="folder" />Change folder<small class="muted">{{ folderName(session.meta.cwd) }}</small>
          </button>
          <!-- Keyed by chat, so a group opened in one starts folded in the next. -->
          <details v-for="{label, list} in files" :key="label + store.state.activeId">
            <summary><Icon name="file" />{{ label }}<small class="muted">{{ list.length }}</small></summary>
            <ul><li v-for="(item, index) in list" :key="index">{{ item }}</li></ul>
          </details>
        </div>
      </div>
    </div>
  </section>
</template>
