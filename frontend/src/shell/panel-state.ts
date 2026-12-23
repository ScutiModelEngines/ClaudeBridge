import {computed, effectScope, inject, nextTick, ref, watch} from "vue"
import {FakeKey, StoreKey, type Store} from "../store/types"
import {useDialogs} from "../ui/dialogs"

// The open chat's row, not the search box: that one would bring up a phone's keyboard.
function focusPanel() {
  const row = document.querySelector<HTMLElement>("#side-panel .fold:not([data-shut=true]) [aria-current=true]")
  ;(row ?? document.querySelector<HTMLElement>(".chat-folder-name"))?.focus()
}

function createPanel(store: Store, fake: boolean) {
  const dialogs = useDialogs()
  const key = fake ? "bridge-demo-panel" : "bridge-ui-panel"
  let saved: {chat?: boolean} = {}
  try { saved = JSON.parse(localStorage.getItem(key) ?? "{}") ?? {} } catch { /* defaults */ }
  // The panel always starts collapsed; only its "This chat" part is remembered.
  const chatOpen = ref(saved.chat === true)
  const query = matchMedia("(width < 700px)")
  const narrow = ref(query.matches)
  const sheetOpen = computed(() => dialogs.state.environment?.open === true)
  const overlaid = computed(() => dialogs.isOpen("mcp") || dialogs.isOpen("connections"))
  const visible = computed(() => narrow.value ? sheetOpen.value : store.state.panelOpen)

  function toggleChat(open = !chatOpen.value) {
    chatOpen.value = open
    try { localStorage.setItem(key, JSON.stringify({chat: open})) } catch { /* private mode */ }
  }

  function show(open: boolean) {
    if (open) {
      for (const name of ["mcp", "connections"] as const) if (dialogs.isOpen(name)) dialogs.close(name)
    }
    store.actions.setPanelOpen(open)
    if (narrow.value) {
      if (open) dialogs.open("environment")
      else if (sheetOpen.value) dialogs.close("environment")
    }
    if (!open) return
    // Twice: the sheet opens one tick after its state changes.
    nextTick(() => nextTick(focusPanel))
  }

  function revealChat() {
    show(true)
    toggleChat(true)
  }

  // The sheet was dismissed by Escape, the backdrop or its close button.
  function sheetDismissed() {
    if (!narrow.value) return
    store.actions.setPanelOpen(false)
    if (document.activeElement?.id !== "chat-query" && !document.querySelector("dialog:modal")) {
      document.getElementById("panel-button")?.focus()
    }
  }

  // The context menu opens the panel through the store; the narrow sheet follows.
  watch(() => store.state.panelOpen, (open) => {
    if (!narrow.value || open === sheetOpen.value) return
    if (open) dialogs.open("environment")
    else dialogs.close("environment")
  })

  query.addEventListener("change", () => {
    narrow.value = query.matches
    if (query.matches) {
      if (store.state.panelOpen && !overlaid.value) show(true)
    } else if (sheetOpen.value) dialogs.close("environment")
  })

  return {chatOpen, narrow, visible, sheetOpen, show, toggleChat, revealChat, sheetDismissed}
}

const panels = new WeakMap<Store, ReturnType<typeof createPanel>>()

export function useSidePanel() {
  const store = inject(StoreKey) as Store
  let panel = panels.get(store)
  if (!panel) {
    const fake = inject(FakeKey, false)
    // Detached: the computed values and watcher outlive the component that asked first.
    panel = effectScope(true).run(() => createPanel(store, fake))!
    panels.set(store, panel)
  }
  return panel
}
