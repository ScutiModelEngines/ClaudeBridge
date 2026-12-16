// Small DOM builders shared by the web UI modules.
export function element(tag, className = "", text = "") {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

export function pageHead(className, title, backClass) {
  const head = element("div", className + " row spread");
  const back = element("a", backClass, "Back");
  back.href = "#";
  // A plain "#" link would resolve against the page's <base> and reload it.
  back.addEventListener("click", (event) => {
    event.preventDefault();
    location.hash = "";
  });
  head.append(element("h2", "", title), back);
  return head;
}

// The button keeps its size while it works: CSS hides the label, and the spinner takes its place.
export function setButtonBusy(button, busy, disabled = busy) {
  button.disabled = disabled;
  button.setAttribute("aria-busy", String(busy));
  const spinner = button.querySelector(".spinner");
  if (spinner) spinner.hidden = !busy;
}
