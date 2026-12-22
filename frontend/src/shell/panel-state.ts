import {computed, effectScope, inject, nextTick, ref, watch} from "vue"
import {FakeKey, StoreKey, type Store} from "../store/types"
import {useDialogs} from "../ui/dialogs"

export type PanelMode = "sessions" | "activity"

function createPanel(store: Store, fake: boolean) {
  const dialogs = useDialogs()
  const key = fake ? "bridge-demo-panel" : "bridge-ui-panel"
  let saved: {mode?: string} = {}
  try { saved = JSON.parse(localStorage.getItem(key) ?? "{}") ?? {} } catch { /* defaults */ }
  // The panel always starts collapsed; only its mode is remembered.
  const mode = ref<PanelMode>(saved.mode === "activity" ? "activity" : "sessions")
  const query = matchMedia("(width < 700px)")
  const narrow = ref(query.matches)
  const reveal = ref<{section: string; stamp: number}>()
  const sheetOpen = computed(() => dialogs.state.environment?.open === true)
  const overlaid = computed(() => dialogs.isOpen("mcp") || dialogs.isOpen("connections"))
  const visible = computed(() => narrow.value ? sheetOpen.value : store.state.panelOpen)

  function save() {
    try { localStorage.setItem(key, JSON.stringify({open: store.state.panelOpen, mode: mode.value})) } catch { /* private mode */ }
  }

  function switchTo(next: PanelMode) {
    mode.value = next
    save()
  }

  function show(open: boolean, next: PanelMode = mode.value) {
    if (open) {
      for (const name of ["mcp", "connections"] as const) if (dialogs.isOpen(name)) dialogs.close(name)
    }
    store.actions.setPanelOpen(open)
    save()
    if (narrow.value) {
      if (open) dialogs.open("environment")
      else if (sheetOpen.value) dialogs.close("environment")
    }
    if (!open) return
    switchTo(next)
    // Twice: the sheet opens one tick after its state changes.
    nextTick(() => nextTick(() => document.getElementById(next + "-tab")?.focus()))
  }

  function revealSection(section: string) {
    show(true, "activity")
    reveal.value = {section, stamp: (reveal.value?.stamp ?? 0) + 1}
  }

  // The sheet was dismissed by Escape, the backdrop or its close button.
  function sheetDismissed() {
    if (!narrow.value) return
    store.actions.setPanelOpen(false)
    save()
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

  return {mode, narrow, visible, sheetOpen, reveal, show, switchTo, revealSection, sheetDismissed}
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
