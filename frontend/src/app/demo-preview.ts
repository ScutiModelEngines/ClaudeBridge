import {nextTick} from "vue"
import type {useSidePanel} from "../shell/panel-state"
import {useDialogs} from "../ui/dialogs"

const frame = () => new Promise((resolve) => requestAnimationFrame(resolve))

// Puts the screen into the state the demo switcher asks for (?fake=1 only).
export function useDemoPreview(panel: ReturnType<typeof useSidePanel>, showSlash: () => void) {
  const dialogs = useDialogs()
  return async function showPreview(name: string) {
    panel.show(false)
    document.getElementById("slash-menu")?.hidePopover?.()
    await nextTick()
    await frame()
    const thread = document.getElementById("thread")
    if (name === "tools" || name === "diffs") {
      const cards = document.querySelectorAll<HTMLElement>("#history .card-toggle[aria-expanded=false]")
      cards.forEach((toggle) => toggle.click())
      await nextTick()
      document.querySelector(name === "tools" ? "#history .tool-card" : "#history .diff-card")?.scrollIntoView({block: "nearest"})
    }
    if (name === "idle" && thread) thread.scrollTop = 0
    if (name === "todo" && thread) thread.scrollTop = thread.scrollHeight
    if (name === "commands") showSlash()
    if (name === "sessions") panel.show(true, "sessions")
    if (name === "new") dialogs.open("new-session")
    if (name === "context") panel.revealSection("context")
    if (name === "environment") {
      panel.show(true, "activity")
      await frame()
      document.querySelector("#side-panel .env-section")?.scrollIntoView({block: "start"})
    }
  }
}
