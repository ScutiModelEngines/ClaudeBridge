import {onBeforeUnmount, onMounted, type Ref} from "vue"

// Sets data-fade-top / data-fade-bottom while the box has more to scroll to.
export function useScrollFade(target: Ref<HTMLElement | undefined>) {
  let resize: ResizeObserver | undefined
  let mutations: MutationObserver | undefined
  function update() {
    const node = target.value
    if (!node) return
    const scrollable = node.scrollHeight - node.clientHeight > 1
    node.toggleAttribute("data-fade-top", scrollable && node.scrollTop > 1)
    node.toggleAttribute("data-fade-bottom", scrollable && node.scrollTop + node.clientHeight < node.scrollHeight - 1)
  }
  function observe() {
    const node = target.value
    if (!node || !resize) return
    resize.disconnect()
    resize.observe(node)
    for (const child of node.children) resize.observe(child)
  }
  onMounted(() => {
    const node = target.value
    if (!node) return
    resize = new ResizeObserver(update)
    mutations = new MutationObserver(() => { observe(); update() })
    mutations.observe(node, {childList: true})
    node.addEventListener("scroll", update, {passive: true})
    observe()
    update()
  })
  onBeforeUnmount(() => {
    resize?.disconnect()
    mutations?.disconnect()
    target.value?.removeEventListener("scroll", update)
  })
}
