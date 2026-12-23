import {onMounted, onUnmounted} from "vue"

// Boxes that fade an edge while there is more to scroll to. The thread, menus and Connections wire their own.
const BOXES = ".chat-list, #this-chat-body > div, .mcp-list, #welcome, #cli-list, .attachment-preview-body, .waiting-list, #workflow-dialog > .dialog-body"

// Only attributes are set, so nothing Vue owns is moved. Boxes come and go with dialogs, hence the page observer.
export function useScrollFades() {
  const boxes = new Set<HTMLElement>()
  let frame = 0
  let resize: ResizeObserver | undefined
  let mutations: MutationObserver | undefined

  function update(box: HTMLElement) {
    const scrollable = box.scrollHeight - box.clientHeight > 1
    box.toggleAttribute("data-fade-top", scrollable && box.scrollTop > 1)
    box.toggleAttribute("data-fade-bottom", scrollable && box.scrollTop + box.clientHeight < box.scrollHeight - 1)
  }
  const onScroll = (event: Event) => update(event.currentTarget as HTMLElement)

  function scan() {
    frame = 0
    for (const box of boxes) if (!box.isConnected) {
      box.removeEventListener("scroll", onScroll)
      resize?.unobserve(box)
      boxes.delete(box)
    }
    for (const box of document.querySelectorAll<HTMLElement>(BOXES)) if (!boxes.has(box)) {
      boxes.add(box)
      box.addEventListener("scroll", onScroll, {passive: true})
    }
    for (const box of boxes) {
      // Observing an element twice does nothing.
      resize?.observe(box)
      for (const child of box.children) resize?.observe(child)
      update(box)
    }
  }
  const schedule = () => { frame ||= requestAnimationFrame(scan) }

  onMounted(() => {
    resize = new ResizeObserver(() => boxes.forEach(update))
    mutations = new MutationObserver(schedule)
    mutations.observe(document.body, {childList: true, subtree: true})
    scan()
  })
  onUnmounted(() => {
    cancelAnimationFrame(frame)
    resize?.disconnect()
    mutations?.disconnect()
    for (const box of boxes) box.removeEventListener("scroll", onScroll)
  })
}
