import {element as el} from "./dom.mjs";
import {nextTab, ROUTER_LABELS} from "./freemodels-ui.mjs";

export function buildSources(root, providers, panelFor) {
  const intro = el("div", "source-intro");
  intro.append(el("h3", "", "FreeModels sources"), el("p", "small muted", "Configure the providers FreeModels uses to discover and qualify model routes."));
  const list = el("section", "source-list-card");
  const heading = el("div", "source-heading");
  const count = el("span", "source-count");
  heading.append(el("h4", "", "Source connections"), count);
  const tabs = el("div", "source-list");
  tabs.setAttribute("role", "tablist");
  tabs.setAttribute("aria-label", "FreeModels source connections");
  tabs.setAttribute("aria-orientation", "vertical");
  list.append(heading, el("p", "source-help", "Select a source to manage its saved connection."), tabs);
  const editor = el("div", "source-editor-card");
  const layout = el("div", "source-layout");
  layout.append(list, editor);
  root.replaceChildren(intro, layout);

  const order = Object.keys(ROUTER_LABELS);
  const rank = (id) => order.includes(id) ? order.indexOf(id) : order.length;
  const rows = [...providers].sort((a, b) => rank(a.id) - rank(b.id));
  const controls = new Map();
  let current = rows[0]?.id;
  for (const provider of rows) {
    const {id, name} = provider;
    const tab = el("button", "source-option");
    tab.type = "button";
    tab.id = `source-tab-${id}`;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", `source-panel-${id}`);
    const status = el("span", "source-ready");
    const address = el("span", "source-address");
    tab.append(el("strong", "", name), status, address);
    tabs.append(tab);
    const panel = el("div");
    panel.id = `source-panel-${id}`;
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", tab.id);
    panel.append(panelFor(provider));
    editor.append(panel);
    controls.set(id, {tab, panel, status, address});
    tab.addEventListener("click", () => select(id));
  }

  function select(id) {
    if (!controls.has(id)) return;
    current = id;
    for (const [key, {tab, panel}] of controls) {
      const selected = key === id;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      panel.hidden = !selected;
    }
  }
  tabs.addEventListener("keydown", (event) => {
    const key = {ArrowDown: "ArrowRight", ArrowUp: "ArrowLeft"}[event.key] ?? event.key;
    const next = nextTab(current, [...controls.keys()], key);
    if (next === null) return;
    event.preventDefault();
    select(next);
    controls.get(next).tab.focus();
  });

  function sync(providers) {
    let configured = 0;
    for (const row of providers) {
      const control = controls.get(row.id);
      if (!control) continue;
      if (row.ready) configured++;
      control.tab.toggleAttribute("data-ready", Boolean(row.ready));
      control.status.textContent = row.ready ? "Configured" : "Not set up";
      try { control.address.textContent = new URL(row.url).host || "URL not set"; }
      catch { control.address.textContent = "URL not set"; }
    }
    count.textContent = `${configured} of ${controls.size} configured`;
  }
  select(current);
  sync(providers);
  return {select, sync};
}
