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
  const close = element("button", "icon-button modal-close");
  close.innerHTML = '<svg class="icon" aria-hidden="true"><use href="#i-close"/></svg>';
  close.setAttribute("aria-label", "Close");
  close.title = "Close";
  close.type = "button";
  close.autofocus = true;
  close.addEventListener("click", () => { location.hash = ""; });
  head.append(element("h2", "", title), close);
  return head;
}

// A highlight that slides to the hovered button of a list (side-panel tools, dropdown menus). A list that is rebuilt
// can drop the node; move() puts it back. The CSS of `className` gives its look.
export function highlighter(container, className) {
  const node = element("span", className);
  node.setAttribute("aria-hidden", "true");
  let target = null;
  function move(button) {
    if (!node.isConnected) { container.prepend(node); target = null; }
    if (button === target) return;
    target = button;
    if (!button || button.disabled) {
      node.classList.remove("visible");
      return;
    }
    const showing = node.classList.contains("visible");
    if (!showing) node.style.transition = "none";
    node.style.transform = `translateY(${button.offsetTop}px)`;
    node.style.height = `${button.offsetHeight}px`;
    if (!showing) {
      node.getBoundingClientRect();
      node.style.transition = "";
    }
    node.classList.add("visible");
  }
  return {node, move};
}

// The button keeps its size while it works: CSS hides the label, and the spinner takes its place.
export function setButtonBusy(button, busy, disabled = busy) {
  button.disabled = disabled;
  button.setAttribute("aria-busy", String(busy));
  const spinner = button.querySelector(".spinner");
  if (spinner) spinner.hidden = !busy;
}
