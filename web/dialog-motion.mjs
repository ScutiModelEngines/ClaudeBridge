// Every modal switches off like a CRT when it closes. The CSS that does it (`dialog[data-closing]`) needs the dialog to stay
// open while it plays, so close() waits for it. This does not depend on the browser animating `display` and `overlay`,
// which not every browser does. Escape, the backdrop, Cancel and Close buttons and method="dialog" forms all end up here.
const nativeClose = HTMLDialogElement.prototype.close;
const nativeShowModal = HTMLDialogElement.prototype.showModal;
const closing = new WeakMap(); // dialog -> function that finishes its close at once
const nativeOpen = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, "open");

// A dialog that is playing its switch-off already counts as closed, so code that checks `dialog.open` (a hash router that
// re-opens an "open" page, a guard that blocks a second open) sees the state the user sees.
Object.defineProperty(HTMLDialogElement.prototype, "open", {
  ...nativeOpen,
  get() { return nativeOpen.get.call(this) && !closing.has(this); }
});

HTMLDialogElement.prototype.close = function close(value) {
  if (!nativeOpen.get.call(this) || closing.has(this)) return;
  const dialog = this;
  this.dataset.closing = "";
  let timer;
  const finish = () => {
    clearTimeout(timer);
    dialog.removeEventListener("animationend", onEnd);
    closing.delete(dialog);
    delete dialog.dataset.closing;
    nativeClose.call(dialog, value);
  };
  const onEnd = (event) => { if (event.target === dialog && ["modal-off", "vt-slide-out"].includes(event.animationName)) finish(); };
  timer = setTimeout(finish, 450); // the animation is 300 ms; never leave a dialog open if it does not run
  closing.set(this, finish);
  this.addEventListener("animationend", onEnd);
};

// Opening a dialog that is still closing ends that close first.
HTMLDialogElement.prototype.showModal = function showModal() {
  closing.get(this)?.();
  return nativeShowModal.call(this);
};

// Escape: the dialog's own cancel handlers run first (some refuse while busy); when none refused, close with the effect.
document.addEventListener("cancel", (event) => {
  const dialog = event.target;
  if (!(dialog instanceof HTMLDialogElement)) return;
  dialog.addEventListener("cancel", (later) => {
    if (later.defaultPrevented) return;
    later.preventDefault();
    dialog.close();
  }, {once: true});
}, true);

document.addEventListener("submit", (event) => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement) || form.method !== "dialog" || event.defaultPrevented) return;
  const dialog = form.closest("dialog");
  if (!dialog) return;
  event.preventDefault();
  dialog.close(event.submitter?.value || undefined);
});
