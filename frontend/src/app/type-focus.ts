import {onMounted, onUnmounted, watch, type Ref} from "vue"
import type {Store} from "../store/types"

const FIELD = "textarea, select, [contenteditable], input:not([type=checkbox], [type=radio], [type=range], [type=file])"

// On the chat page the message box takes the focus after a load, a tab switch or a return to the window,
// and a character typed while no other field has the focus goes into it.
export function useTypeFocus(store: Store, welcome: Ref<boolean>, focusBox: () => void) {
  const free = () => !welcome.value && !document.activeElement?.matches(FIELD) && !document.querySelector(".menu:popover-open")

  function settle() {
    const {activeId, byId} = store.state
    const asked = activeId !== null && byId[activeId]?.pendingPermission // its Allow button has the focus
    if (free() && !asked && !matchMedia("(pointer: coarse)").matches) focusBox() // a touch keyboard would cover the chat
  }
  function onKeydown(event: KeyboardEvent) {
    const typed = [...event.key].length === 1 && event.key !== " " // Space presses buttons and scrolls
    const shortcut = (event.ctrlKey || event.altKey || event.metaKey) && !event.getModifierState("AltGraph")
    // The browser types the character into whatever has the focus after this handler.
    if (typed && !shortcut && !event.defaultPrevented && !event.isComposing && free()) focusBox()
  }

  watch(() => store.state.activeId, () => {
    // A row of the session list keeps the focus for its own keys (Ctrl+A).
    if (!document.activeElement?.closest("#side-panel")) settle()
  }, {flush: "post"})
  onMounted(() => {
    window.addEventListener("focus", settle)
    document.addEventListener("keydown", onKeydown)
  })
  onUnmounted(() => {
    window.removeEventListener("focus", settle)
    document.removeEventListener("keydown", onKeydown)
  })
  return settle
}
