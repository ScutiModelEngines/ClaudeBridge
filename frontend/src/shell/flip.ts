import {nextTick} from "vue"

// Slides the children from where they were to where the change puts them, matched by data-position-key.
export async function flip(parent: HTMLElement | null | undefined, change: () => void) {
  const before = new Map<string | undefined, DOMRect>()
  for (const node of parent?.children ?? []) before.set((node as HTMLElement).dataset.positionKey, node.getBoundingClientRect())
  change()
  await nextTick()
  for (const node of parent?.children ?? []) {
    const old = before.get((node as HTMLElement).dataset.positionKey)
    if (!old || (!old.width && !old.height)) continue
    const {left, top} = node.getBoundingClientRect()
    if (left !== old.left || top !== old.top) {
      node.animate([{transform: `translate(${old.left - left}px, ${old.top - top}px)`}, {transform: "none"}],
        {duration: 180, easing: "ease-out"})
    }
  }
}
