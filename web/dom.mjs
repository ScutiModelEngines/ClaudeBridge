// Small DOM builders shared by the web UI modules.
export function element(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

// Heading row of a hash-routed modal (#mcp, #providers): clearing the hash closes it.
export function pageHead(className, title) {
  const head = element("div", className + " row spread");
  const close = element("button", "", "Close");
  close.type = "button";
  close.autofocus = true;
  close.addEventListener("click", () => { location.hash = ""; });
  head.append(element("h2", "", title), close);
  return head;
}

// The button keeps its size while it works: CSS hides the label, and the spinner takes its place.
export function setButtonBusy(button, busy, disabled = busy) {
  button.disabled = disabled;
  button.setAttribute("aria-busy", String(busy));
  const spinner = button.querySelector(".spinner");
  if (spinner) spinner.hidden = !busy;
}
