<script setup lang="ts">
import {computed, inject, nextTick, onMounted, ref, watch} from "vue"
import {useAlerts} from "./app/alerts"
import {findMessage, revealTarget} from "./thread/reveal-target"
import {toast, toastError} from "./ui/toasts"
import {useBridge} from "./app/bridge"
import {useNoticeToasts} from "./app/notice-toasts"
import {useDemoPreview} from "./app/demo-preview"
import {useDockSlide, useSingleNewChat} from "./app/new-chat"
import {revealFirstView} from "./app/first-view"
import {useOverlayAddress} from "./app/overlays"
import {useScrollFades} from "./app/scroll-fades"
import {useStartup} from "./app/startup"
import {useTabKeys} from "./app/tab-keys"
import {useShortcuts} from "./shell/shortcut-keys"
import {useTypeFocus} from "./app/type-focus"
import {useViewport} from "./app/viewport"
import ChatMetrics from "./composer/ChatMetrics.vue"
import Composer from "./composer/Composer.vue"
import FooterLine from "./composer/FooterLine.vue"
import PermissionCard from "./composer/PermissionCard.vue"
import TodoBlock from "./composer/TodoBlock.vue"
import ConnectionsDialog from "./connections/ConnectionsDialog.vue"
import AttachmentPreview from "./dialogs/AttachmentPreview.vue"
import ConfirmDialog from "./dialogs/ConfirmDialog.vue"
import EndSessionDialog from "./dialogs/EndSessionDialog.vue"
import FolderDialog from "./dialogs/folder/FolderDialog.vue"
import McpDialog from "./dialogs/McpDialog.vue"
import SandboxDialog from "./dialogs/sandbox/SandboxDialog.vue"
import InfoDialog from "./dialogs/session/InfoDialog.vue"
import NewSessionDialog from "./dialogs/session/NewSessionDialog.vue"
import NewSessionForm from "./dialogs/session/NewSessionForm.vue"
import ShareDialog from "./dialogs/session/ShareDialog.vue"
import TaskToast from "./dialogs/session/TaskToast.vue"
import PasswordDialog from "./dialogs/PasswordDialog.vue"
import SettingsDialog from "./dialogs/SettingsDialog.vue"
import ConversationSearchDialog from "./shell/ConversationSearchDialog.vue"
import TaskCenterPanel from "./shell/TaskCenterPanel.vue"
import ChangesPanel from "./thread/ChangesPanel.vue"
import ComparisonPanel from "./thread/ComparisonPanel.vue"
import FailoverForm from "./connections/FailoverForm.vue"
import "./styles/comparison.css"
import WorkflowDialog from "./dialogs/workflow/WorkflowDialog.vue"
import ChatNameBar from "./shell/ChatNameBar.vue"
import CommandDialog from "./shell/CommandDialog.vue"
import ContextMenu from "./shell/ContextMenu.vue"
import EnvironmentSheet from "./shell/EnvironmentSheet.vue"
import {openNewChat} from "./shell/new-chats"
import {useSidePanel} from "./shell/panel-state"
import SidePanel from "./shell/SidePanel.vue"
import TopBar from "./shell/TopBar.vue"
import {useWelcomeSwap} from "./shell/welcome-swap"
import HandoffDialog from "./thread/HandoffDialog.vue"
import RecoveryPanel from "./shell/RecoveryPanel.vue"
import WelcomeScreen from "./shell/WelcomeScreen.vue"
import type {Command as MenuItem} from "./dialogs/session/menu-item"
import {FakeKey, StoreKey, TransportKey} from "./store/types"
import {folderName} from "./thread/recent-chats"
import ThreadView from "./thread/ThreadView.vue"
import {useDialogs} from "./ui/dialogs"
import ToastStack from "./ui/ToastStack.vue"

const store = inject(StoreKey)!
const transport = inject(TransportKey)!
const fake = inject(FakeKey, false)
const dialogs = useDialogs()
const panel = useSidePanel()

const composer = ref<InstanceType<typeof Composer>>()
const thread = ref<InstanceType<typeof ThreadView>>()
const commandDialog = ref<InstanceType<typeof CommandDialog>>()
const welcome = ref<InstanceType<typeof WelcomeScreen>>()
const contextMenu = ref<InstanceType<typeof ContextMenu>>()
const searchOpen = ref(false)
const dock = ref<HTMLElement>()
const fresh = computed(() => thread.value?.fresh ?? false)
const folder = computed(() => folderName(store.state.byId[store.state.activeId ?? ""]?.meta.cwd ?? ""))
useDockSlide(dock, () => fresh.value, () => store.state.activeId)
useSingleNewChat(store, (id) => composer.value?.read(id))

const {loading, error, load} = useStartup(store, transport, fake)
const {shown, hold} = useWelcomeSwap(loading, error)
const {status, starting, update, restart, stop} = useBridge(transport)
useAlerts(store, fake)
useNoticeToasts(store, error)
useViewport(panel.narrow)
useScrollFades()
useOverlayAddress(panel)
useTabKeys(store, fake)
useShortcuts({
  commands: () => commandDialog.value?.show(),
  "new-chat": () => openNewChat(store, () => dialogs.open("new-session")),
  "chat-search": searchChat,
  "tool-search": () => thread.value?.toggleToolSearch(),
  "prompt-library": () => window.dispatchEvent(new Event("bridge:prompts")),
})

const docked = computed(() => panel.visible.value && !panel.narrow.value)
const focusComposer = () => composer.value?.focus()
const settleFocus = useTypeFocus(store, shown, focusComposer)
const openMenu = (event: MouseEvent, items: MenuItem[]) => contextMenu.value?.open(event, items)

// A session opened from the welcome card: the card switches off and stays until the session has loaded.
let focusAfterSwap = false
function cardAnimation(value: string) {
  const card = welcome.value?.card
  if (card) card.style.animation = value
}
function onStart() {
  hold.value = true
  cardAnimation("vt-crt-off 460ms cubic-bezier(.55, 0, .35, 1) both")
}
function onCreated() {
  focusAfterSwap = true
  hold.value = false
}
function onFailed() {
  hold.value = false
  cardAnimation("vt-crt-on 460ms cubic-bezier(.2, .6, .3, 1) both")
}
watch(shown, (welcomeShown) => {
  if (welcomeShown) return cardAnimation("")
  if (focusAfterSwap) focusComposer()
  focusAfterSwap = false
}, {flush: "post"})

async function openMatch({conversationId, messageId}: {conversationId: string; messageId: string}) {
  try {
    const existing = store.state.sessions.find(s => s.claude_session_id === conversationId || s.id === conversationId)
    const row = existing ?? await store.actions.createSession({resume: conversationId})
    store.actions.select(row.id)
    if (!messageId) return
    await nextTick()
    const history = document.getElementById("history") ?? undefined
    if (!history) return
    const reveal = () => {
      if (store.state.activeId !== row.id) return true
      const target = findMessage(history, messageId)
      if (!target) return false
      void revealTarget(history, target)
      return true
    }
    if (reveal()) return
    const observer = new MutationObserver(() => {
      if (reveal()) { observer.disconnect(); clearTimeout(timeout) }
    })
    const timeout = setTimeout(() => {
      observer.disconnect()
      if (!reveal()) toast("warning", "The matching turn is unavailable.")
    }, 15000)
    observer.observe(history, {childList: true, subtree: true})
  } catch (error) { toastError(error) }
}

async function searchChat() {
  // The narrow sheet is modal: the search box behind it cannot take the focus.
  if (panel.narrow.value && panel.sheetOpen.value) {
    panel.show(false)
    await nextTick()
    await nextTick()
  }
  thread.value?.toggleSearch()
}
async function onSearchToggle(open: boolean, restoreFocus: boolean) {
  searchOpen.value = open
  if (open || !restoreFocus) return
  await nextTick()
  const button = document.getElementById("chat-search-button")
  const usable = button && !button.closest("[hidden], [inert], dialog:not([open])")
  ;(usable ? button : document.getElementById("panel-button"))?.focus()
}

watch(() => dialogs.state["new-session"]?.open, async (open) => {
  if (open !== false) return
  await nextTick()
  if (document.activeElement === document.body) document.getElementById("panel-button")?.focus()
})

let markReady = () => {}
const ready = new Promise<void>((resolve) => { markReady = resolve })
onMounted(async () => {
  await load()
  await nextTick()
  await revealFirstView(store, () => shown.value)
  settleFocus()
  markReady()
})

const showPreview = useDemoPreview(panel, () => composer.value?.showSlash())
defineExpose({chat: {ready, showPreview}})
</script>

<template>
  <EnvironmentSheet />
  <div class="app" :data-fake="fake ? '' : undefined" :hidden="status !== null">
    <TopBar :hidden="shown" @context-menu="openMenu" />
    <WelcomeScreen ref="welcome" :hidden="!shown" @stop-bridge="stop" @restart-bridge="restart" @update-bridge="update">
      <NewSessionForm v-if="shown" inline @start="onStart" @created="onCreated" @failed="onFailed" />
    </WelcomeScreen>
    <div class="workspace" :data-panel="docked" :hidden="shown">
      <SidePanel :loading="loading" :error="error" :search-open="searchOpen" @stop-bridge="stop" @restart-bridge="restart"
        @update-bridge="update" @context-menu="openMenu" @search-chat="searchChat" />
      <main class="conversation" :data-fresh="fresh ? '' : undefined" aria-label="Session conversation">
        <Teleport to="#phone-title" defer :disabled="!panel.narrow.value">
          <ChatNameBar><ChatMetrics @show-context="panel.revealChat()" /></ChatNameBar>
        </Teleport>
        <ThreadView ref="thread" :composer="composer" :loading="loading" @search-toggle="onSearchToggle">
          <template #todo><TodoBlock /></template>
          <template #permission><PermissionCard @cleared="focusComposer" /></template>
        </ThreadView>
        <div ref="dock" class="dock">
          <h2 v-if="fresh" class="new-chat-title">What should we do in {{ folder }}?</h2>
          <Composer ref="composer" />
          <FooterLine :loading="loading" />
        </div>
      </main>
    </div>
  </div>

  <div v-if="status" class="bridge-status">
    <p class="muted" role="status">{{ status.text }}</p>
    <button v-if="status.start" type="button" class="primary" @click="starting">Start bridge</button>
  </div>

  <div class="demo-switcher" :hidden="!fake">
    <label for="demo-state">Preview</label>
    <select data-plain id="demo-state">
      <option value="idle">Idle chat</option><option value="streaming">Streaming</option>
      <option value="tools">Tool calls</option><option value="diffs">Edit and Write</option>
      <option value="permission">Permission</option><option value="todo">Tasks</option>
      <option value="usage">Usage banner</option><option value="provider">Provider error</option>
      <option value="commands">Slash commands</option><option value="environment">Environment</option>
      <option value="context">Context usage</option><option value="sessions">Sessions</option>
      <option value="new">New session</option>
    </select>
  </div>

  <NewSessionDialog @created="focusComposer" />
  <InfoDialog />
  <Teleport to=".topbar" defer><CommandDialog ref="commandDialog" /></Teleport>
  <ShareDialog />
  <ConnectionsDialog />
  <McpDialog />
  <SettingsDialog />
  <PasswordDialog />
  <FolderDialog />
  <SandboxDialog />
  <EndSessionDialog />
  <ConfirmDialog />
  <AttachmentPreview />
  <WorkflowDialog />
  <TaskToast />
  <ToastStack />
  <ContextMenu ref="contextMenu" />
  <HandoffDialog />
  <RecoveryPanel />
  <ConversationSearchDialog @navigate="openMatch" />
  <TaskCenterPanel />
  <ChangesPanel />
  <ComparisonPanel />
  <FailoverForm />
</template>
