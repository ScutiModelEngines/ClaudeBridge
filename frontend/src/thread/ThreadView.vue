<script setup lang="ts">
import {computed, inject, provide, reactive, ref, shallowRef, watch} from "vue"
import {runAction} from "../composer/actions"
import {canSend} from "../store/store"
import {StoreKey} from "../store/types"
import Icon from "../ui/Icon.vue"
import ChatSearch from "./ChatSearch.vue"
import HistoryNode from "./HistoryNode.vue"
import {buildHistory, type HistoryModel} from "./history-model"
import LiveRun from "./LiveRun.vue"
import {reuse} from "./stable"
import {ThreadKey, type ComposerPort, type ThreadContext} from "./types"
import {useThreadScroll} from "./use-scroll"

const props = defineProps<{composer?: ComposerPort; loading?: boolean}>()
const emit = defineEmits<{"search-toggle": [open: boolean, restoreFocus: boolean]}>()
defineSlots<{todo?: () => unknown; permission?: () => unknown}>()

const store = inject(StoreKey)!
const thread = ref<HTMLElement>()
const history = ref<HTMLElement>()
const search = ref<InstanceType<typeof ChatSearch>>()

const sessionId = computed(() => store.state.activeId)
const session = computed(() => sessionId.value === null ? undefined : store.state.byId[sessionId.value])
const waiting = computed(() => session.value?.status === "waiting_permission" || !!session.value?.pendingPermission)
const rework = computed(() => canSend(session.value?.status) && !session.value?.starting && !waiting.value)

const ui: ThreadContext["ui"] = reactive({cards: new Set<string>(), thinking: new Set<string>(),
  folds: new Map<string, boolean>(), editing: null})
// Shared with the composer: it holds a new message back until the rewind has finished.
const run: ThreadContext["run"] = (kind, operation) => runAction(store, kind, operation)

provide(ThreadKey, {
  get sessionId() { return sessionId.value },
  get session() { return session.value },
  get rework() { return rework.value },
  get composer() { return props.composer },
  ui, run
})

let previous: HistoryModel | undefined
const model = shallowRef<HistoryModel>({items: [], empty: true})
watch(() => buildHistory(session.value, {
  busy: ["requesting", "streaming"].includes(session.value?.status ?? ""),
  done: canSend(session.value?.status),
  editingId: ui.editing?.messageId
}), (next) => {
  previous = {items: reuse(previous?.items, next.items), empty: next.empty}
  model.value = previous
}, {immediate: true})
const opening = computed(() => model.value.empty && !waiting.value && (session.value ? !!session.value.loading : !!props.loading))

const {atEnd, sync, jump} = useThreadScroll({
  thread,
  sessionId: () => sessionId.value,
  content: [() => model.value.items, () => session.value?.pendingPermission, () => session.value?.permissionResult,
    () => session.value?.todos, () => session.value?.status],
  hold: () => search.value?.hasMatch() ?? false
})

watch(sessionId, () => {
  search.value?.close()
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

defineExpose({
  toggleSearch: () => search.value?.toggle(),
  closeSearch: (restoreFocus = false) => search.value?.close(restoreFocus),
  jumpToLatest: jump
})
</script>

<template>
  <ChatSearch ref="search" :thread="thread" :history="history"
    @toggle="(open, restoreFocus) => emit('search-toggle', open, restoreFocus)" />
  <section ref="thread" class="thread" id="thread" aria-label="Conversation history" tabindex="0" @scroll.passive="sync">
    <div ref="history" id="history">
      <HistoryNode v-for="node in model.items" :key="sessionId + node.kind + node.key" :node="node" />
    </div>
    <LiveRun :session="session"><slot name="todo" /></LiveRun>
    <div id="thread-loading" class="skeleton" role="status" v-if="opening"><span class="sr-only">Loading conversation…</span><i></i><i></i><i></i><i></i><i></i><i></i><i></i><i></i></div>
    <div id="new-history" class="message" :hidden="!model.empty || waiting || opening">
      <p class="muted">{{ session ? "Start by describing what to work on in this folder." : "Start a new session to begin." }}</p>
    </div>
    <slot name="permission" />
  </section>
  <button type="button" class="jump-latest row" id="jump-latest" aria-controls="thread"
    :hidden="!session || atEnd" @click="jump">Jump to latest <Icon name="down" /></button>
</template>
