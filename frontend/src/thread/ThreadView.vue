<script setup lang="ts">
import {computed, inject, onMounted, onUnmounted, provide, reactive, ref, shallowRef, watch} from "vue"
import {runAction} from "../composer/actions"
import {canSend} from "../store/store"
import {StoreKey} from "../store/types"
import Icon from "../ui/Icon.vue"
import {toast} from "../ui/toasts"
import ChatSearch from "./ChatSearch.vue"
import EmptyChat from "./EmptyChat.vue"
import {buildHistory} from "./history-model"
import LiveRun from "./LiveRun.vue"
import PinList from "./PinList.vue"
import {findCard, findMessage, revealTarget} from "./reveal-target"
import {reuse} from "./stable"
import ToolSearch from "./ToolSearch.vue"
import TurnItem from "./TurnItem.vue"
import {groupTurns, type TurnNode} from "./turns"
import {ThreadKey, type ComposerPort, type ThreadContext} from "./types"
import {hintFor} from "../shell/shortcuts"
import {useThreadScroll} from "./use-scroll"

const props = defineProps<{composer?: ComposerPort; loading?: boolean}>()
const emit = defineEmits<{"search-toggle": [open: boolean, restoreFocus: boolean]}>()
defineSlots<{todo?: () => unknown; permission?: () => unknown}>()

const store = inject(StoreKey)!
const thread = ref<HTMLElement>()
const history = ref<HTMLElement>()
const search = ref<InstanceType<typeof ChatSearch>>()
const toolSearch = ref<InstanceType<typeof ToolSearch>>()
const pinList = ref<InstanceType<typeof PinList>>()
const toolSearchButton = ref<HTMLButtonElement>()
const toolsOpen = ref(false)

const sessionId = computed(() => store.state.activeId)
const session = computed(() => sessionId.value === null ? undefined : store.state.byId[sessionId.value])
const waiting = computed(() => session.value?.status === "waiting_permission" || !!session.value?.pendingPermission)
const rework = computed(() => canSend(session.value?.status) && !session.value?.starting && !waiting.value)

const ui: ThreadContext["ui"] = reactive({cards: new Set<string>(), thinking: new Set<string>(),
  folds: new Map<string, boolean>(), editing: null})
// Shared with the composer: it holds a new message back until the rewind has finished.
const run: ThreadContext["run"] = (kind, operation) => runAction(store, kind, operation)

const WORK_COLUMN_FROM = 600
const wide = ref(innerWidth > WORK_COLUMN_FROM)
let widthObserver: ResizeObserver | undefined
onMounted(() => {
  widthObserver = new ResizeObserver(([entry]) => {
    const width = (entry.target as HTMLElement).offsetWidth
    if (width) wide.value = width > WORK_COLUMN_FROM // 0 while the start panel shows
  })
  widthObserver.observe(thread.value!)
})
onUnmounted(() => widthObserver?.disconnect())

provide(ThreadKey, {
  get sessionId() { return sessionId.value },
  get session() { return session.value },
  get rework() { return rework.value },
  get composer() { return props.composer },
  get wide() { return wide.value },
  ui, run
})

interface Model { turns: TurnNode[]; empty: boolean }
let previous: Model | undefined
const model = shallowRef<Model>({turns: [], empty: true})
const toolSearchTitle = computed(() => `Search tool calls (${hintFor("tool-search")})`)
watch(() => buildHistory(session.value, {
  busy: ["requesting", "streaming"].includes(session.value?.status ?? ""),
  done: canSend(session.value?.status),
  editingId: ui.editing?.messageId
}), (next) => {
  previous = {turns: reuse(previous?.turns, groupTurns(next.items)), empty: next.empty}
  model.value = previous
}, {immediate: true})
const opening = computed(() => model.value.empty && !waiting.value && (session.value ? !!session.value.loading : !!props.loading))
const fresh = computed(() => !!session.value && model.value.empty && !waiting.value && !opening.value)

const {atEnd, sync, jump} = useThreadScroll({
  thread,
  sessionId: () => sessionId.value,
  content: [() => model.value.turns, () => session.value?.pendingPermission, () => session.value?.permissionResult,
    () => session.value?.todos, () => session.value?.status],
  hold: () => search.value?.hasMatch() ?? false
})

watch(sessionId, () => {
  search.value?.close()
  toolSearch.value?.close()
  toolsOpen.value = false
  ui.cards.clear()
  ui.thinking.clear()
  ui.folds.clear()
  ui.editing = null
  previous = undefined
})
watch(() => session.value?.messages.length, () => {
  if (ui.editing && !session.value?.messages.some((message) => message.message_id === ui.editing?.messageId)) {
    ui.editing = null
  }
})

async function jumpToMessage(messageId: string) {
  const ok = await revealTarget(history.value, findMessage(history.value, messageId))
  if (!ok) toast("warning", "That pinned reply is no longer in this chat.")
}

async function jumpToCard(turnKey: string, cardKey: string) {
  const ok = await revealTarget(history.value, findCard(history.value, turnKey, cardKey))
  if (!ok) toast("warning", "That tool call is no longer in this chat.")
}

function onSearchToggle(open: boolean, restoreFocus: boolean) {
  if (open) toolSearch.value?.close()
  emit("search-toggle", open, restoreFocus)
}

function onToolSearchToggle(open: boolean, restoreFocus: boolean) {
  toolsOpen.value = open
  if (open) search.value?.close()
  if (!open && restoreFocus) toolSearchButton.value?.focus()
}

defineExpose({
  fresh,
  toggleSearch: () => search.value?.toggle(),
  closeSearch: (restoreFocus = false) => search.value?.close(restoreFocus),
  togglePins: () => pinList.value?.toggle(),
  toggleToolSearch: () => toolSearch.value?.toggle(),
  jumpToLatest: jump
})
</script>

<template>
  <ChatSearch ref="search" :thread="thread" :history="history"
    @toggle="onSearchToggle" />
  <ToolSearch ref="toolSearch" :turns="model.turns" @toggle="onToolSearchToggle" @jump="jumpToCard" />
  <PinList ref="pinList" @jump="jumpToMessage" />
  <section ref="thread" class="thread" id="thread" :data-wide="wide" aria-label="Conversation history" tabindex="0" @scroll.passive="sync">
    <div ref="history" id="history">
      <TurnItem v-for="turn in model.turns" :key="sessionId + turn.key" :node="turn" />
    </div>
    <LiveRun :session="session"><slot name="todo" /></LiveRun>
    <div v-if="opening" id="thread-loading" role="status">
      <span class="sr-only">Loading conversation…</span>
      <div v-for="turn in 2" :key="turn" class="turn" aria-hidden="true">
        <div class="turn-ask"><div class="turn-ask-bubble"><div class="turn-ask-text"><span class="skeleton-value" /></div></div></div>
        <div class="turn-body"><div class="turn-answer"><span v-for="line in 6" :key="line" class="skeleton-value" /></div></div>
      </div>
    </div>
    <div id="new-history" class="message" :hidden="!model.empty || waiting || opening">
      <EmptyChat v-if="session && fresh" :key="sessionId!" :session="session" />
      <p v-else-if="!session" class="muted">Start a new session to begin.</p>
    </div>
    <slot name="permission" />
  </section>
  <button type="button" class="jump-latest" id="jump-latest" aria-controls="thread" title="Jump to latest" aria-label="Jump to latest"
    :hidden="!session || atEnd" @click="jump"><Icon name="down" /></button>
  <button v-if="!model.empty" ref="toolSearchButton" type="button" class="tool-search-button" id="tool-search-button"
    aria-controls="tool-search" :aria-expanded="toolsOpen" aria-label="Search tool calls" :title="toolSearchTitle"
    @click="toolSearch?.toggle()"><Icon name="terminal" /></button>
</template>

<style scoped>
.tool-search-button {
  grid-area: 2 / 1; align-self: end; justify-self: end; z-index: 1; display: grid; place-items: center;
  width: 34px; height: 34px; margin: 0 calc(var(--side) + var(--sb)) 50px 0; padding: 0; border-radius: 50%;
  background: var(--hover); color: var(--accent);
}
.tool-search-button .icon { width: 15px; height: 15px; }
.tool-search-button[aria-expanded=true] { background: var(--accent-soft); }
@media (max-width: 699px) {
  .tool-search-button { width: 44px; height: 44px; margin-block-end: 60px; }
}
</style>
