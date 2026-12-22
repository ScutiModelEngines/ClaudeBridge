export type Drop = (source: string, target: string | null, position: string | null, leave: boolean) => void

interface Point {
  target: HTMLElement
  position: "before" | "after" | "merge"
  leave?: boolean
}

// Drag and drop reordering of [data-drag-id] children; returns the cleanup.
export function bindReorder(container: HTMLElement, axis: "x" | "y", drop: Drop) {
  const zone: HTMLElement = axis === "x" ? container.closest<HTMLElement>(".tabs") ?? container : container
  const listeners = new AbortController()
  let source: string | undefined
  let marker: HTMLElement | undefined
  let slot: HTMLElement | undefined
  let dragItem: HTMLElement | undefined
  let sourceGroupRect: DOMRect | undefined
  let animations: Animation[] = []
  let tabPoints: {el: HTMLElement; rect: DOMRect}[] = []

  function clearMarker() {
    if (marker) delete marker.dataset.dropPosition
    marker = undefined
  }
  function stopAnimations() {
    for (const animation of animations) animation.cancel()
    animations = []
  }
  function visible() {
    return ([...container.children] as HTMLElement[]).filter((el) => el.getClientRects().length)
  }
  function reflow(change: () => void) {
    const before = new Map(visible().map((el) => [el, el.getBoundingClientRect()]))
    change()
    stopAnimations()
    if (axis !== "x") return
    for (const [el, old] of before) {
      if (!el.isConnected || !el.getClientRects().length) continue
      const dx = old.left - el.getBoundingClientRect().left
      if (Math.abs(dx) > 1) animations.push(el.animate(
        [{transform: `translateX(${dx}px)`}, {transform: "none"}], {duration: 160, easing: "ease-out"}))
    }
  }
  function clearDrag() {
    dragItem?.classList.remove("tab-dragging")
    dragItem = undefined
    sourceGroupRect = undefined
    delete container.dataset.dragging
    stopAnimations()
    slot?.remove()
    slot = undefined
    tabPoints = []
  }
  function removeSlot() {
    if (slot?.isConnected) reflow(() => slot?.remove())
  }
  function placeSlot(point: Point) {
    if (!slot) return
    if (point.position === "merge") return removeSlot()
    const flowTarget = point.target.closest<HTMLElement>(".tab-stack") ?? point.target
    const ref = point.position === "after" ? flowTarget.nextElementSibling : flowTarget
    const node = slot
    if (node.isConnected && (ref === node || node.nextElementSibling === ref)) return
    const entering = !node.isConnected
    reflow(() => container.insertBefore(node, ref))
    if (entering) node.animate([{opacity: 0}, {opacity: 1}], {duration: 140, easing: "ease-out"})
  }
  function targetAt(event: DragEvent): Point | null {
    if (!source) return null
    if (axis === "y") {
      const target = (event.target as Element).closest<HTMLElement>("[data-drop-id]")
      if (!target || target.dataset.dropId === source) return null
      const rect = target.getBoundingClientRect()
      return {target, position: (event.clientY - rect.top) / rect.height >= 0.5 ? "after" : "before"}
    }
    const x = event.clientX
    const leave = Boolean(sourceGroupRect && (x < sourceGroupRect.left || x > sourceGroupRect.right))
    for (const {el, rect} of tabPoints) {
      if (x <= rect.left || x >= rect.right || el.dataset.dropId === source) continue
      const ratio = (x - rect.left) / rect.width
      const position = el.dataset.dropId?.startsWith("tab:") && ratio >= 0.25 && ratio <= 0.75
        ? "merge" : ratio >= 0.5 ? "after" : "before"
      return {target: el, position, leave}
    }
    const others = tabPoints.filter(({el}) => el.dataset.dropId !== source)
    if (!others.length) return null
    const first = others.reduce((best, point) => point.rect.left < best.rect.left ? point : best)
    if (x < first.rect.left) return {target: first.el, position: "before", leave}
    const last = others.reduce((best, point) => point.rect.right > best.rect.right ? point : best)
    return x > last.rect.right ? {target: last.el, position: "after", leave} : null
  }
  function onStart(event: DragEvent) {
    const dragEl = (event.target as Element).closest<HTMLElement>("[data-drag-id]")
    source = dragEl?.dataset.dragId
    if (!source || !dragEl || !event.dataTransfer) return
    event.dataTransfer.effectAllowed = "move"
    event.dataTransfer.setData("text/plain", source)
    if (axis !== "x") return
    const item = dragEl.closest<HTMLElement>(source.startsWith("group:") ? ".tab-stack" : ".tab") ?? dragEl
    sourceGroupRect = source.startsWith("tab:") ? dragEl.closest(".tab-stack")?.getBoundingClientRect() : undefined
    const rect = item.getBoundingClientRect()
    const style = getComputedStyle(item)
    // A bare gap that follows the pointer, not part of the component tree.
    slot = document.createElement("div")
    slot.className = "tab-drop-placeholder"
    slot.setAttribute("aria-hidden", "true")
    Object.assign(slot.style, {width: `${rect.width}px`, height: `${rect.height}px`, marginBlockStart: style.marginBlockStart,
      marginBlockEnd: style.marginBlockEnd, borderRadius: style.borderRadius})
    const host = item.parentElement === container ? item : item.closest<HTMLElement>(".tab-stack")
    dragItem = item
    container.dataset.dragging = ""
    tabPoints = [...container.querySelectorAll<HTMLElement>(".tab[data-drop-id]"),
      ...container.querySelectorAll<HTMLElement>(".tab-stack[data-drop-id]")].map((el) => ({el, rect: el.getBoundingClientRect()}))
    // Swap the source for the placeholder after the browser has taken its drag image.
    setTimeout(() => {
      if (dragItem !== item || !slot) return
      if (host?.parentElement === container && !slot.isConnected) container.insertBefore(slot, host)
      item.classList.add("tab-dragging")
    }, 0)
  }
  function onOver(event: DragEvent) {
    const point = targetAt(event)
    if (!point) return clearMarker()
    event.preventDefault()
    if (event.dataTransfer) event.dataTransfer.dropEffect = "move"
    if (marker !== point.target) clearMarker()
    marker = point.target
    marker.dataset.dropPosition = point.position
    if (axis === "x") placeSlot(point)
  }
  function onDrop(event: DragEvent) {
    const point = targetAt(event)
    clearMarker()
    const sourceId = source
    if (!point || !sourceId) return
    event.preventDefault()
    source = undefined
    if (axis === "x") clearDrag()
    drop(sourceId, point.target.dataset.dropId ?? null, point.position, Boolean(point.leave))
  }
  function onEnd(event: DragEvent) {
    const sourceId = source
    const rect = sourceGroupRect
    const outside = Boolean(rect && (event.clientX < rect.left || event.clientX > rect.right
      || event.clientY < rect.top || event.clientY > rect.bottom))
    source = undefined
    clearMarker()
    if (axis !== "x") return
    clearDrag()
    if (sourceId && outside) drop(sourceId, null, null, true)
  }
  const {signal} = listeners
  zone.addEventListener("dragstart", onStart, {signal})
  zone.addEventListener("dragover", onOver, {signal})
  zone.addEventListener("dragleave", (event) => {
    if (zone.contains(event.relatedTarget as Node | null)) return
    clearMarker()
    removeSlot()
  }, {signal})
  zone.addEventListener("drop", onDrop, {signal})
  zone.addEventListener("dragend", onEnd, {signal})
  return () => {
    listeners.abort()
    clearDrag()
  }
}
