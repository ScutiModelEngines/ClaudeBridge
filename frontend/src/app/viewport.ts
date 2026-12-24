import {onMounted, onUnmounted, watch, type Ref} from "vue"

// Marks the page while a phone keyboard covers part of it, so style.css can shrink the app to what is left.
export function useViewport(narrow: Ref<boolean>) {
  let initial = 0
  let frame = 0
  const height = () => window.visualViewport?.height ?? innerHeight

  function apply() {
    frame = 0
    const focused = document.activeElement?.matches("textarea, input:not([type=checkbox])")
    const root = document.documentElement
    if (!focused && initial - height() < 120) initial = innerHeight
    const keyboard = narrow.value && focused && initial - height() > 120 && (window.visualViewport?.scale ?? 1) === 1
    root.dataset.keyboard = String(Boolean(keyboard))
    if (keyboard) {
      root.style.setProperty("--visual-height", Math.round(height()) + "px")
      // Safari on iOS lays the keyboard over the page; other browsers shrink the page, and this is 0.
      const covered = innerHeight - height() - (window.visualViewport?.offsetTop ?? 0)
      root.style.setProperty("--keyboard", Math.max(0, Math.round(covered)) + "px")
    } else {
      root.style.removeProperty("--visual-height")
      root.style.removeProperty("--keyboard")
    }
  }
  function schedule() {
    frame ||= requestAnimationFrame(apply)
  }
  function reset() {
    initial = Math.max(innerHeight, window.visualViewport?.height ?? 0)
    schedule()
  }
  watch(narrow, reset)

  onMounted(() => {
    reset()
    window.addEventListener("resize", schedule)
    window.visualViewport?.addEventListener("resize", schedule)
    window.visualViewport?.addEventListener("scroll", schedule)
    document.addEventListener("focusin", schedule)
    document.addEventListener("focusout", schedule)
  })
  onUnmounted(() => {
    cancelAnimationFrame(frame)
    window.removeEventListener("resize", schedule)
    window.visualViewport?.removeEventListener("resize", schedule)
    window.visualViewport?.removeEventListener("scroll", schedule)
    document.removeEventListener("focusin", schedule)
    document.removeEventListener("focusout", schedule)
  })
}
