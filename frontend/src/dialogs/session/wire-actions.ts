import {underline} from "../../shell/underline"

// Buttons side by side in a dialog slide one hover between them.
function wireRow(container: HTMLElement, edge: "left" | "bottom") {
  const bar = document.createElement("span")
  bar.className = "bar-indicator"
  bar.setAttribute("aria-hidden", "true")
  bar.dataset.edge = edge
  container.dataset.slide = ""
  container.append(bar)
  const line = underline(bar, () => [...container.querySelectorAll<HTMLElement>(":scope > button:not(.primary):not(.icon-button)")])
  container.addEventListener("pointermove", line.move)
  container.addEventListener("pointerleave", line.leave)
}

function wire(root: ParentNode) {
  root.querySelectorAll<HTMLElement>(".dialog-actions").forEach((actions) => {
    if (actions.dataset.slide === undefined) wireRow(actions, actions.closest("#confirm-action") ? "bottom" : "left")
  })
}

// Wires the dialogs present now and those added later; returns the stop function.
export function wireActions(): () => void {
  wire(document)
  const observer = new MutationObserver((records) => {
    for (const {addedNodes} of records) for (const node of addedNodes) {
      if (!(node instanceof Element) || node.classList.contains("bar-indicator")) continue
      wire(node.parentElement ?? node)
    }
  })
  observer.observe(document.body, {childList: true, subtree: true})
  return () => observer.disconnect()
}
