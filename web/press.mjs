// Press feedback for action buttons (skill: action-feedback). One module for icon and label buttons:
// the button is ignored while busy, keeps its size, shows loading (lazy work) or a result, holds it for HOLD_MS, then restores.
import {element} from "./dom.mjs";

export const HOLD_MS = 1000;
let tip;

export function showTip(button, text) {
  if (button.checkVisibility?.() === false) return; // its panel was closed or switched while it worked
  if (!tip) {
    tip = element("div", "copy-tip");
    tip.setAttribute("popover", "manual");
    tip.setAttribute("role", "status");
    document.body.append(tip);
  }
  tip.hidePopover?.();
  tip.textContent = text;
  delete tip.dataset.placed;
  tip.showPopover();
  const anchor = button.getBoundingClientRect(), box = tip.getBoundingClientRect();
  const above = anchor.top - box.height - 6;
  tip.style.left = Math.max(4, Math.min(anchor.left + anchor.width / 2 - box.width / 2, innerWidth - box.width - 4)) + "px";
  tip.style.top = (above >= 4 ? above : anchor.bottom + 6) + "px";
  tip.dataset.placed = "";
}
export const hideTip = () => tip?.hidePopover?.();

// Button that is hidden or removed by its own press: only the press animation, nothing to wait for.
export function pressOnly(button) {
  button.dataset.pressed = "";
  button.addEventListener("animationend", () => delete button.dataset.pressed, {once: true});
}

// Runs `work` for a button and shows the result. Returns null when the press is ignored, else {ok, value, error}.
// Icon button (class icon-button): icon swap, loading spinner, "tip" popover. Label button: label swap, loading dots, no popover.
// options: lazy (work needs time: show loading until it ends), done / fail (icon name or label), loading (label while busy),
// tip / failTip (popover text) and done / fail of a label button may be functions of the result or the error, spinner (extra class for a custom loading animation), label (element holding the label; required when the button also holds an icon or other children).
export async function press(button, work, options = {}) {
  if (button.dataset.pressing !== undefined) return null;
  const {lazy = false, done, fail, loading, tip: doneTip, failTip, spinner = "", label} = options;
  const isIcon = button.classList.contains("icon-button");
  const box = button.getBoundingClientRect();
  button.dataset.pressing = "";
  button.setAttribute("aria-disabled", "true");
  button.style.width = box.width + "px";
  button.style.height = box.height + "px";
  const use = isIcon ? button.querySelector("use") : null;
  const holder = isIcon ? null : label ?? button;
  const original = isIcon ? use?.getAttribute("href") : holder.textContent;
  let spin;
  if (lazy) {
    if (isIcon) { spin = element("span", "spinner press-spinner " + spinner); button.append(spin); button.dataset.loading = ""; }
    else { holder.textContent = loading ?? original; holder.dataset.dots = ""; }
  }
  let ok = true, value, error;
  try { value = await work(); } catch (caught) { ok = false; error = caught; }
  spin?.remove();
  delete button.dataset.loading;
  if (holder) delete holder.dataset.dots;
  const state = ok ? "done" : "failed";
  const text = (option, fallback) => typeof option === "function" ? option(ok ? value : error) : option ?? fallback;
  button.dataset[state] = "";
  if (isIcon) {
    use?.setAttribute("href", "#i-" + (ok ? done ?? "check" : fail ?? "close"));
    showTip(button, ok ? text(doneTip, "Done") : text(failTip, error?.message ?? "Failed"));
  } else holder.textContent = ok ? text(done, "Done") : text(fail, "Failed");
  setTimeout(() => {
    delete button.dataset[state];
    delete button.dataset.pressing;
    button.removeAttribute("aria-disabled");
    button.style.width = button.style.height = "";
    if (isIcon) { use?.setAttribute("href", original); hideTip(); } else holder.textContent = original;
  }, HOLD_MS);
  return {ok, value, error};
}
