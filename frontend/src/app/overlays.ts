import {onMounted, onUnmounted, watch} from "vue"
import type {useSidePanel} from "../shell/panel-state"
import {useDialogs} from "../ui/dialogs"

// MCP servers (#mcp) and Connections (#providers, #providers/<id>) keep their addresses, so a reload reopens them.
export function useOverlayAddress(panel: ReturnType<typeof useSidePanel>) {
  const dialogs = useDialogs()

  function fromAddress() {
    const {hash} = location
    const [page, id] = hash.split("/")
    if (page === "#mcp") {
      if (!dialogs.isOpen("mcp")) dialogs.open("mcp")
    } else if (dialogs.isOpen("mcp")) dialogs.close("mcp")
    if (page === "#providers") {
      if (!dialogs.isOpen("connections")) dialogs.open("connections", id)
    } else if (dialogs.isOpen("connections")) dialogs.close("connections")
  }

  function follow(open: boolean, page: string) {
    const current = location.hash.split("/")[0]
    if (open) {
      if (panel.narrow.value && panel.sheetOpen.value) panel.show(false)
      if (current !== page) location.hash = page
    } else if (current === page) location.hash = ""
  }
  watch(() => dialogs.isOpen("mcp"), (open) => follow(open, "#mcp"))
  watch(() => dialogs.isOpen("connections"), (open) => follow(open, "#providers"))

  onMounted(() => {
    window.addEventListener("hashchange", fromAddress)
    fromAddress()
  })
  onUnmounted(() => window.removeEventListener("hashchange", fromAddress))
}
