export const HOLD_MS = 1000

let tip: HTMLDivElement | null

export function showTip(button: HTMLElement, text: string) {
  if (button.checkVisibility?.() === false) return // its panel was closed or switched while it worked
  if (!tip) {
    tip = document.createElement("div")
    tip.className = "copy-tip"
    tip.setAttribute("popover", "manual")
    tip.setAttribute("role", "status")
    document.body.append(tip)
  }
  tip.hidePopover?.()
  tip.textContent = text
  delete tip.dataset.placed
  tip.showPopover()
  const anchor = button.getBoundingClientRect(), box = tip.getBoundingClientRect()
  const above = anchor.top - box.height - 6
  tip.style.left = Math.max(4, Math.min(anchor.left + anchor.width / 2 - box.width / 2, innerWidth - box.width - 4)) + "px"
  tip.style.top = (above >= 4 ? above : anchor.bottom + 6) + "px"
  tip.dataset.placed = ""
}

export function hideTip() {
  tip?.hidePopover?.()
}

export function pressOnly(button: HTMLElement) {
  button.dataset.pressed = ""
  button.addEventListener("animationend", () => delete button.dataset.pressed, {once: true})
}

export interface PressOptions {
  lazy?: boolean
  done?: string | ((value: unknown) => string)
  fail?: string | ((error: unknown) => string)
  loading?: string
  tip?: string | ((value: unknown) => string)
  failTip?: string | ((error: unknown) => string)
  spinner?: string
  label?: HTMLElement
}

export interface PressResult {
  ok: boolean
  value?: unknown
  error?: unknown
}

export async function press(button: HTMLElement, work: () => unknown, options: PressOptions = {}): Promise<PressResult | null> {
  if (button.dataset.pressing !== undefined) return null
  const {lazy = false, done, fail, loading, tip: doneTip, failTip, spinner = "", label} = options
  const isIcon = button.classList.contains("icon-button")
  const box = button.getBoundingClientRect()
  button.dataset.pressing = ""
  button.setAttribute("aria-disabled", "true")
  button.style.width = box.width + "px"
  button.style.height = box.height + "px"
  const use = isIcon ? button.querySelector("use") : null
  const holder = isIcon ? null : label ?? button
  const original = isIcon ? use?.getAttribute("href") : holder?.textContent
  let spin: HTMLElement | null = null
  if (lazy) {
    if (isIcon) {
      spin = document.createElement("span")
      spin.className = "spinner press-spinner" + (spinner ? " " + spinner : "")
      button.append(spin)
      button.dataset.loading = ""
    } else if (holder) {
      holder.textContent = loading ?? original ?? ""
      holder.dataset.dots = ""
    }
  }
  let ok = true, value: unknown, error: unknown
  try { value = await work(); } catch (caught) { ok = false; error = caught }
  spin?.remove()
  delete button.dataset.loading
  if (holder) delete holder.dataset.dots
  const state = ok ? "done" : "failed"
  const text = (option: string | ((v: unknown) => string) | undefined, fallback: string): string =>
    typeof option === "function" ? option(ok ? value : error) : option ?? fallback
  button.dataset[state] = ""
  if (isIcon) {
    use?.setAttribute("href", "#i-" + (ok ? (done ?? "check") : (fail ?? "close")))
    showTip(button, ok ? text(doneTip, "Done") : text(failTip, error instanceof Error ? error.message : "Failed"))
  } else if (holder) {
    holder.textContent = ok ? text(done, "Done") : text(fail, "Failed")
  }
  setTimeout(() => {
    delete button.dataset[state]
    delete button.dataset.pressing
    button.removeAttribute("aria-disabled")
    button.style.width = button.style.height = ""
    if (isIcon) { use?.setAttribute("href", original ?? ""); hideTip() }
    else if (holder) holder.textContent = original ?? ""
  }, HOLD_MS)
  return {ok, value, error}
}

export function setButtonBusy(button: HTMLButtonElement, busy: boolean, disabled = busy) {
  button.disabled = disabled
  button.setAttribute("aria-busy", String(busy))
  const spinner = button.querySelector<HTMLElement>(".spinner")
  if (spinner) spinner.hidden = !busy
}
