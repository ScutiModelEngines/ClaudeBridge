// The sliding mark under a row of icon buttons; `bar` is the .bar-indicator span the template declares.
export function underline(bar: HTMLElement, buttons: () => HTMLElement[]) {
  let target: HTMLElement | null = null
  function show(button: HTMLElement | null) {
    if (button === target) return
    target = button
    if (!button) return bar.classList.remove("visible")
    const showing = bar.classList.contains("visible")
    if (!showing) bar.style.transition = "none"
    bar.style.width = `${button.offsetWidth}px`
    bar.style.height = `${button.offsetHeight}px`
    bar.style.borderRadius = getComputedStyle(button).borderBottomLeftRadius
    bar.style.transform = `translate(${button.offsetLeft}px, ${button.offsetTop}px)`
    bar.dataset.tone = button.matches(".stop-bridge, .error") ? "error" : ""
    if (!showing) {
      bar.getBoundingClientRect()
      bar.style.transition = ""
    }
    bar.classList.add("visible")
  }
  function move(event: PointerEvent) {
    if (event.pointerType === "touch") return
    const list = buttons().filter((button) => !button.hidden && !(button as HTMLButtonElement).disabled)
    const hit = list.find((button) => button.contains(event.target as Node))
    if (hit) return show(hit)
    const boxes = list.map((button) => button.getBoundingClientRect())
    const inside = boxes.length
      && event.clientX >= Math.min(...boxes.map((r) => r.left)) - 6 && event.clientX <= Math.max(...boxes.map((r) => r.right)) + 6
      && event.clientY >= Math.min(...boxes.map((r) => r.top)) - 6 && event.clientY <= Math.max(...boxes.map((r) => r.bottom)) + 6
    if (!inside) show(null)
  }
  return {move, leave: () => show(null)}
}
