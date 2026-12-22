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

// A line under the hovered icon button that slides from button to button. `buttons()` lists the group; the line stays on the
// last button while the pointer is in the gaps of the group's box and goes away when the pointer leaves that box.
export function underliner(container, buttons, edge = "bottom", className = "bar-indicator") {
  const node = element("span", className);
  node.setAttribute("aria-hidden", "true");
  node.dataset.edge = edge;
  container.dataset.slide = "";
  container.append(node);
  let target = null;
  const show = (button) => {
    if (button === target) return;
    target = button;
    if (!button) { node.classList.remove("visible"); return; }
    const showing = node.classList.contains("visible");
    if (!showing) node.style.transition = "none";
    // The node is the button's own box with only a bottom border, so the line curves up with the rounded corners and thins out at the ends.
    node.style.width = `${button.offsetWidth}px`;
    node.style.height = `${button.offsetHeight}px`;
    node.style.borderRadius = getComputedStyle(button).borderBottomLeftRadius;
    node.style.transform = `translate(${button.offsetLeft}px, ${button.offsetTop}px)`;
    node.dataset.tone = button.matches(".stop-bridge, .error") ? "error" : "";
    if (!showing) { node.getBoundingClientRect(); node.style.transition = ""; }
    node.classList.add("visible");
  };
  container.addEventListener("pointermove", (event) => {
    if (event.pointerType === "touch") return;
    const list = buttons().filter((button) => !button.hidden && !button.disabled);
    const hit = list.find((button) => button.contains(event.target));
    if (hit) return show(hit);
    const boxes = list.map((button) => button.getBoundingClientRect());
    const inside = boxes.length && event.clientX >= Math.min(...boxes.map((r) => r.left)) - 6 && event.clientX <= Math.max(...boxes.map((r) => r.right)) + 6
      && event.clientY >= Math.min(...boxes.map((r) => r.top)) - 6 && event.clientY <= Math.max(...boxes.map((r) => r.bottom)) + 6;
    if (!inside) show(null);
  });
  container.addEventListener("pointerleave", () => show(null));
  return node;
}

// The tab that an arrow, Home or End key moves to; null for any other key.
export function nextTab(current, keys, key) {
  const index = keys.indexOf(current);
  if (index < 0) return null;
  if (key === "ArrowRight") return keys[(index + 1) % keys.length];
  if (key === "ArrowLeft") return keys[(index - 1 + keys.length) % keys.length];
  if (key === "Home") return keys[0];
  if (key === "End") return keys[keys.length - 1];
  return null;
}

// The button keeps its size while it works: CSS hides the label, and the spinner takes its place.
export function setButtonBusy(button, busy, disabled = busy) {
  button.disabled = disabled;
  button.setAttribute("aria-busy", String(busy));
  const spinner = button.querySelector(".spinner");
  if (spinner) spinner.hidden = !busy;
}
