import {nextTick} from "vue"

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
