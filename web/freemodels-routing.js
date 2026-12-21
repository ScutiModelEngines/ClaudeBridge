import {element as el} from "./dom.mjs";
import {ROUTER_LABELS, routingDetails} from "./freemodels-ui.mjs";

function metric(label, text) {
  const card = el("div", "routing-metric");
  card.append(el("span", "routing-label", label), el("strong", "", String(text)));
  return card;
}

function value(label, text) {
  const cell = el("div", "routing-value");
  cell.append(el("span", "routing-label", label), el("strong", "", text));
  return cell;
}

function latencyText(ms) {
  if (ms == null) return "—";
  return ms >= 1000 ? `${(ms / 1000).toFixed(ms >= 10000 ? 0 : 1)} s` : `${Math.round(ms)} ms`;
}

function routeName(route) {
  const name = el("div", "routing-route-name");
  name.append(el("span", "routing-label", ROUTER_LABELS[route.router] ?? route.router), el("strong", "", route.model_id));
  return name;
}

function routeList(routes, emptyText, cooling = false) {
  if (!routes.length) return el("p", "routing-description", emptyText);
  const list = el("ol", "routing-routes");
  list.setAttribute("role", "list");
  routes.forEach((route, index) => {
    const row = el("li", "routing-route" + (cooling ? " routing-cooling" : ""));
    if (!cooling) row.append(el("span", "routing-rank", String(index + 1)));
    const price = el("span", "routing-price" + (route.assumed ? " assumed" : ""), route.assumed ? "Assumed free" : "Free verified");
    row.append(routeName(route), price,
      value("Recent success", route.recent_success_rate == null ? "—" : `${Math.round(route.recent_success_rate * 100)}%`),
      value("Median latency", latencyText(route.median_latency_ms)));
    if (cooling) {
      const until = route.cooldown_until ? ` until ${new Date(route.cooldown_until * 1000).toLocaleString()}` : "";
      row.append(el("span", "routing-cooldown", `Cooling down${until}`));
    }
    list.append(row);
  });
  return list;
}

function section(title, description, content) {
  const node = el("section", "routing-section");
  const head = el("div", "routing-section-head");
  const copy = el("div");
  copy.append(el("h3", "", title), el("p", "routing-description", description));
  head.append(copy);
  node.append(head, content);
  return node;
}

function strategyBlock(lines) {
  const details = el("details", "routing-strategy");
  const summary = el("summary", "", "Routing strategy");
  const right = el("span", "row small muted", `${lines.length} rule${lines.length === 1 ? "" : "s"}`);
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", "#i-chevron");
  svg.append(use);
  right.append(svg);
  summary.append(right);
  const list = el("ul");
  for (const line of lines) list.append(el("li", "", line));
  details.append(summary, list);
  return details;
}

export function createRoutingDialog() {
  const dialog = el("dialog", "freemodels-routing-dialog");
  dialog.id = "freemodels-routing-dialog";
  const title = el("h2", "");
  title.id = "freemodels-routing-title";
  dialog.setAttribute("aria-labelledby", title.id);
  const head = el("div", "routing-head");
  const intro = el("div");
  const description = el("p", "routing-description");
  const badge = el("span", "connections-badge routing-ready small");
  intro.append(title, description);
  head.append(intro, badge);
  const body = el("div", "freemodels-routing-body");
  const actions = el("div", "dialog-actions");
  const close = el("button", "primary", "Close");
  close.type = "button";
  close.autofocus = true;
  close.addEventListener("click", () => dialog.close());
  actions.append(el("p", "routing-description", "Smart routing skips cooled or unavailable routes."), close);
  dialog.append(head, body, actions);

  function render(choice, kind, label, strategy) {
    const isTier = kind === "tier";
    const {active, cooling, verified} = routingDetails((isTier ? choice.routes : choice.smart_routes) ?? []);
    title.textContent = `${label} routing`;
    description.textContent = `${isTier ? "Smart tier" : "Named model"} · Route selection and performance`;
    badge.textContent = choice.available ? "Ready" : "Unavailable";
    badge.toggleAttribute("data-ready", Boolean(choice.available));

    const previous = body.querySelector(".routing-strategy");
    const expanded = dialog.open && previous?.open;
    const focused = dialog.open && previous?.contains(document.activeElement);
    const scroll = dialog.open ? body.scrollTop : 0;
    const metrics = el("div", "routing-metrics");
    metrics.append(metric("Active routes", active.length), metric("Verified free", verified), metric("Cooling down", cooling.length));
    body.replaceChildren(metrics, section("Active routes", "Tried in priority order. Highest priority first.",
      routeList(active, `No active Smart-qualified routes for this ${isTier ? "tier" : "named model"} right now.`)));
    if (cooling.length) body.append(section("Cooling down", "Temporarily skipped by Smart routing.", routeList(cooling, "", true)));
    if (!isTier) {
      const catalog = el("ul", "routing-catalog");
      catalog.setAttribute("role", "list");
      for (const route of choice.routes ?? []) {
        const item = el("li");
        item.append(routeName(route), el("span", "routing-label", route.status ?? ""));
        catalog.append(item);
      }
      body.append(section("Catalog routes", "Model IDs reported by connected providers.", catalog.childElementCount ? catalog : el("p", "routing-description", "Not listed in available catalogs.")));
    }
    if (strategy.length) {
      const details = strategyBlock(strategy);
      details.open = Boolean(expanded);
      body.append(details);
      if (focused) details.querySelector("summary").focus({preventScroll: true});
    } else if (focused) close.focus({preventScroll: true});
    body.scrollTop = scroll;
  }

  function show() {
    if (!dialog.open) dialog.showModal();
    body.scrollTop = 0;
    close.focus();
  }

  return {dialog, render, show};
}
