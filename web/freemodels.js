// FreeModels under Connections: routing status, service benchmark import and custom benchmark.
import {element as el, setButtonBusy as setBusy} from "./dom.mjs";
import {benchmarkProgress, nextTab, ROUTER_LABELS, routeMatches} from "./freemodels-ui.mjs";

const ROUTER_OPTIONS = Object.entries(ROUTER_LABELS);
const IMPORT_FILE_HINTS = {
  omniroute: "Pick OmniRouteService/.analysis/_omniroute_tests.csv, the model test log.",
  freellmapi: "Pick FreeLLMApiService/.analysis/_models_tests.csv, the model test log.",
};
const TIER_OPTIONS = [["light", "Light"], ["standard", "Standard"], ["heavy", "Heavy"], ["extreme", "Extreme"]];
const TIER_LABELS = Object.fromEntries(TIER_OPTIONS);
const POLL_MS = 1000;
let fieldCount = 0;

function actionButton(label, className, type = "button") {
  const button = el("button", "connections-button " + className);
  button.type = type;
  const spinner = el("span", "spinner");
  spinner.hidden = true;
  button.append(el("span", "", label), spinner);
  return button;
}

function field(label, control, hint) {
  const wrap = el("div", "connections-field");
  const id = control.id || "learning-field-" + ++fieldCount;
  control.id = id;
  const name = el("label", "connections-label", label);
  name.htmlFor = id;
  wrap.append(name, control);
  if (hint) {
    const note = el("span", "connections-hint small muted", hint);
    note.id = id + "-hint";
    control.setAttribute("aria-describedby", note.id);
    wrap.append(note);
  }
  return wrap;
}

function section(title, ...children) {
  const wrap = el("section", "connections-section");
  wrap.append(el("h4", "", title), ...children);
  return wrap;
}

function textInput(name, type = "text") {
  const input = el("input");
  input.type = type;
  input.name = name;
  input.autocomplete = "off";
  input.spellcheck = false;
  return input;
}

function numberInput(name, min, max, value) {
  const input = textInput(name, "number");
  input.min = String(min);
  input.max = String(max);
  input.step = "1";
  input.inputMode = "numeric";
  input.value = value;
  return input;
}

function selectInput(name, options) {
  const select = el("select");
  select.name = name;
  for (const [value, label] of options) select.append(new Option(label, value));
  return select;
}

function note(className) {
  const node = el("p", className);
  node.hidden = true;
  return node;
}

function say(node, text) {
  node.textContent = text ?? "";
  node.hidden = !text;
}

function routesKey(row) {
  return JSON.stringify([row.router, row.model_id, row.upstream_id]);
}

export function initFreeModels({api, refreshProviders, sources, onTab}) {
  let statusRequest = 0;
  let candidatesByKey = new Map();
  const selectedRoutes = new Map();
  const importStates = new Map();
  let benchmarkPreviewId = null;
  let benchmarkVersion = 0;
  let runId = null;
  let pollTimer = null;
  let pollToken = 0;
  let lastRunKey = "";
  let runFinishedNotified = false;
  let currentRunState = "idle";

  const card = el("div", "connections-card freemodels-card");
  card.dataset.info = "Configure OmniRoute, FreeLLMAPI, OpenCode, FreeClaudeCode, OpenLLM and 9Router as sources, qualify routes with benchmarks, and review what Smart routing uses.";
  const badge = el("span", "connections-badge small", "Loading…");
  card.badge = badge;

  async function notifyEligibility() {
    try {
      await refreshProviders?.();
    } catch {
      // The action itself succeeded; the next provider refresh will catch up.
    }
  }

  // ----- Smart status -----------------------------------------------

  const tiersList = el("div", "freemodels-tiers");
  const modelsList = el("div", "freemodels-tiers freemodels-named-models");
  const otherModelsList = el("div", "freemodels-tiers freemodels-named-models");
  let statusTiers = [];
  let statusStrategy = [];
  let statusNamedStrategy = [];
  let routingChoice = null;
  let routingKind = null;

  const routingDialog = el("dialog", "freemodels-routing-dialog");
  routingDialog.id = "freemodels-routing-dialog";
  const routingTitle = el("h2", "");
  routingTitle.id = "freemodels-routing-title";
  routingDialog.setAttribute("aria-labelledby", routingTitle.id);
  const routingBody = el("div", "freemodels-routing-body");
  const routingActions = el("div", "dialog-actions");
  const routingClose = el("button", "primary", "Close");
  routingClose.type = "button";
  routingClose.autofocus = true;
  routingClose.addEventListener("click", () => routingDialog.close());
  routingActions.append(routingClose);
  routingDialog.append(routingTitle, routingBody, routingActions);
  routingDialog.addEventListener("close", () => {
    routingChoice = null;
    routingKind = null;
  });

  const statusNote = note("small muted");
  statusNote.role = "status";
  const statusError = note("small error result-note");
  statusError.role = "alert";
  const refreshButton = el("button", "icon-button connections-button secondary");
  refreshButton.type = "button";
  refreshButton.title = refreshButton.ariaLabel = "Refresh status";
  const refreshIcon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const refreshUse = document.createElementNS("http://www.w3.org/2000/svg", "use");
  refreshIcon.setAttribute("class", "icon");
  refreshIcon.setAttribute("aria-hidden", "true");
  refreshUse.setAttribute("href", "#i-retry");
  refreshIcon.append(refreshUse);
  const refreshSpinner = el("span", "spinner");
  refreshSpinner.hidden = true;
  refreshButton.append(refreshIcon, refreshSpinner); // while busy the spinner takes the icon's place
  const statusActions = el("div", "connections-toolbar"); // sits on the "Smart tiers" title row, at the right
  statusActions.append(refreshButton);

  function tierLabel(choice) {
    return choice.label ?? TIER_LABELS[String(choice.id).replace(/^freemodels-/, "")] ?? choice.id;
  }

  function latencyText(ms) {
    if (ms == null) return "";
    return ms >= 1000 ? `${(ms / 1000).toFixed(ms >= 10000 ? 0 : 1)} s` : `${Math.round(ms)} ms`;
  }

  function renderRouteList(routes, emptyText) {
    if (!routes.length) return el("p", "small muted", emptyText);
    const list = el("ol", "freemodels-tier-routes");
    for (const route of routes) {
      const item = el("li", "freemodels-tier-route");
      const cooldown = route.cooled
        ? `Cooling down${route.cooldown_until ? ` until ${new Date(route.cooldown_until * 1000).toLocaleString()}` : ""}`
        : "";
      const details = [
        cooldown,
        route.assumed ? "Assumed free" : "Free verified",
        route.recent_success_rate != null ? `${Math.round(route.recent_success_rate * 100)}% recent success` : "",
        route.median_latency_ms != null ? `median ${latencyText(route.median_latency_ms)}` : "",
      ].filter(Boolean);
      item.append(el("span", "freemodels-tier-route-model", `${ROUTER_LABELS[route.router] ?? route.router} · ${route.model_id}`),
        el("span", "small muted", details.join(" · ")));
      list.append(item);
    }
    return list;
  }

  function renderRoutingContent(choice, kind) {
    const label = tierLabel(choice);
    const own = Array.isArray(choice?.strategy) ? choice.strategy.filter((line) => typeof line === "string" && line) : [];
    const strategy = kind === "tier" ? statusStrategy : [...own, ...statusNamedStrategy];
    routingTitle.textContent = `${label} routing`;
    routingBody.replaceChildren();
    if (strategy.length) {
      const group = el("div", "freemodels-routing-group");
      const strategyList = el("ul", "freemodels-strategy small muted");
      for (const line of strategy) strategyList.append(el("li", "", line));
      group.append(el("h3", "", "Routing strategy"), strategyList);
      routingBody.append(group);
    }
    const smartRoutes = (kind === "tier" ? choice.routes : choice.smart_routes) ?? [];
    const activeRoutes = smartRoutes.filter((route) => !route.cooled);
    const coolingRoutes = smartRoutes.filter((route) => route.cooled);
    const group = el("div", "freemodels-routing-group");
    group.append(el("h3", "", kind === "tier"
        ? "Models routed on this tier (priority order)" : "Models routed on this named model (priority order)"),
      renderRouteList(activeRoutes, kind === "tier"
        ? "No active Smart-qualified routes for this tier right now."
        : "No active Smart-qualified routes for this named model right now."));
    routingBody.append(group);
    if (coolingRoutes.length) {
      const coolingGroup = el("div", "freemodels-routing-group");
      coolingGroup.append(el("h3", "", "Qualified routes cooling down"), renderRouteList(coolingRoutes, ""));
      routingBody.append(coolingGroup);
    }
    if (kind !== "tier") {
      const catalogRoutes = Array.isArray(choice.routes) ? choice.routes : [];
      const catalogGroup = el("div", "freemodels-routing-group");
      catalogGroup.append(el("h3", "", "Catalog routes"));
      if (catalogRoutes.length) {
        const list = el("ul", "freemodels-named-routes small muted");
        for (const route of catalogRoutes) {
          list.append(el("li", "", `${ROUTER_LABELS[route.router] ?? route.router} · ${route.model_id} · ${route.status}`));
        }
        catalogGroup.append(list);
      } else {
        catalogGroup.append(el("p", "small muted", "Not listed in available catalogs."));
      }
      routingBody.append(catalogGroup);
    }
  }

  function openRoutingDialog(choice, kind) {
    routingChoice = choice;
    routingKind = kind;
    renderRoutingContent(choice, kind);
    if (!routingDialog.open) routingDialog.showModal();
    routingClose.focus();
  }

  async function togglePin(choice, button) {
    button.disabled = true;
    try {
      await api.putFreeModelsPinned(choice.id, !choice.pinned);
      await loadStatus();
      await notifyEligibility();
    } catch (failure) {
      delete statusError.dataset.hint;
      say(statusError, failure.message);
      button.disabled = false;
    }
  }

  function pinToggle(choice) {
    const button = el("button", "icon-button freemodels-pin");
    button.type = "button";
    button.setAttribute("aria-pressed", String(Boolean(choice.pinned)));
    button.setAttribute("aria-label", `${choice.pinned ? "Unpin" : "Pin"} ${tierLabel(choice)}`);
    button.title = choice.pinned ? "Unpin" : "Pin";
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    const use = document.createElementNS(ns, "use");
    svg.setAttribute("class", "icon");
    svg.setAttribute("aria-hidden", "true");
    use.setAttribute("href", "#i-pin");
    svg.append(use);
    button.append(svg);
    button.addEventListener("click", () => togglePin(choice, button));
    return button;
  }

  function renderChoices(list, choices, emptyText, kind) {
    if (!choices.length) {
      list.replaceChildren(el("p", "small muted", emptyText));
      return;
    }
    list.replaceChildren(...choices.map((choice) => {
      const button = el("button", "freemodels-tier freemodels-tier-button");
      button.type = "button";
      button.toggleAttribute("data-available", Boolean(choice.available));
      button.setAttribute("aria-haspopup", "dialog");
      button.setAttribute("aria-controls", routingDialog.id);
      const copy = el("div", "freemodels-tier-copy");
      // The mark is the tier's icon (the plug for a model with no tier); green when available, which is all the status shown.
      const tierKey = kind === "tier" ? String(choice.id).replace(/^freemodels-/, "") : choice.tier;
      const glyph = tierKey && document.getElementById("i-t-" + tierKey) ? "t-" + tierKey : "plug";
      const mark = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
      mark.setAttribute("class", "icon freemodels-tier-icon");
      mark.setAttribute("aria-hidden", "true");
      use.setAttribute("href", "#i-" + glyph);
      mark.append(use);
      copy.append(el("span", "freemodels-tier-name", tierLabel(choice)));
      const tierName = kind === "named" && choice.tier ? ` · ${TIER_LABELS[choice.tier] ?? choice.tier}` : "";
      button.title = tierLabel(choice) + tierName + (choice.available ? ": available" : ": unavailable");
      button.append(mark, copy);
      button.addEventListener("click", () => openRoutingDialog(choice, kind));
      if (kind !== "named") return button;
      const tile = el("div", "freemodels-tile");
      tile.append(button, pinToggle(choice));
      return tile;
    }));
  }

  // ----- Service benchmark import -----------------------------------

  const importSources = el("div", "freemodels-import-sources");
  const importControls = new Map();
  for (const [router, label] of ROUTER_OPTIONS) {
    const file = textInput("file", "file");
    file.accept = ".csv,text/csv";
    const csv = el("textarea");
    csv.name = "csv_" + router;
    csv.rows = 6;
    csv.spellcheck = false;
    csv.placeholder = "id,status,tools,free,seconds,combo\nmodel/id:free,ok,yes,yes,1.2,heavy";
    const source = el("fieldset", "freemodels-source");
    const sourceBody = el("div", "freemodels-source-body");
    sourceBody.append(
      field("Load export file", file, IMPORT_FILE_HINTS[router]),
      field("Benchmark export (CSV)", csv, "Load a file or paste the export. Import sends no generation requests."));
    source.append(el("legend", "", label), sourceBody);
    importSources.append(source);
    importControls.set(router, {file, csv});
  }
  const importAssumed = el("label", "freemodels-route");
  const importAssumedBox = el("input");
  importAssumedBox.type = "checkbox";
  importAssumed.append(importAssumedBox,
    el("span", "freemodels-route-text", "Allow assumed-free imported rows in Smart — may incur charges"));
  const importPricing = el("div", "freemodels-pricing");
  importPricing.append(importAssumed);
  importAssumedBox.addEventListener("change", () => {
    for (const [router] of ROUTER_OPTIONS) {
      invalidateImport(router, "Import option changed. Preview again before importing.");
    }
  });
  const importStatus = note("small muted freemodels-import-notes");
  importStatus.role = "status";
  const importError = note("small error result-note freemodels-import-notes");
  importError.role = "alert";
  const previewImport = actionButton("Preview import", "secondary");
  const importButton = actionButton("Import matching rows", "primary");
  importButton.disabled = true;
  const importActions = el("div", "connections-actions row");
  importActions.append(previewImport, importButton);
  let importPreviewing = false;
  let importImporting = false;

  function importState(router) {
    if (!importStates.has(router)) {
      importStates.set(router, {
        csv: "", previewId: null, status: "", error: "", reading: false, invalid: false, version: 0
      });
    }
    return importStates.get(router);
  }

  function renderImport() {
    const states = ROUTER_OPTIONS.map(([router]) => [router, importState(router)]);
    const reading = states.some(([, state]) => state.reading);
    const status = [];
    const errors = [];
    for (const [router, label] of ROUTER_OPTIONS) {
      const state = importState(router);
      if (state.status) status.push(`${label}: ${state.status}`);
      if (state.error) errors.push(`${label}: ${state.error}`);
    }
    say(importStatus, status.join("\n"));
    say(importError, errors.join("\n"));
    setBusy(previewImport, importPreviewing);
    previewImport.disabled = importPreviewing || importImporting || reading;
    setBusy(importButton, importImporting);
    importButton.disabled = importPreviewing || importImporting || !states.some(([, state]) => state.previewId);
  }

  function invalidateImport(router, message = "") {
    const state = importState(router);
    const had = Boolean(state.previewId);
    state.version++;
    state.previewId = null;
    state.reading = false;
    state.invalid = false;
    state.error = "";
    state.status = had ? message : "";
    importControls.get(router).csv.removeAttribute("aria-invalid");
    renderImport();
  }

  for (const [router] of ROUTER_OPTIONS) {
    const {file, csv} = importControls.get(router);
    csv.addEventListener("input", () => {
      importState(router).csv = csv.value;
      invalidateImport(router, "Export changed. Preview again before importing.");
    });
    file.addEventListener("change", async () => {
      const selected = file.files?.[0];
      if (!selected) return;
      const state = importState(router);
      invalidateImport(router, "Export changed. Preview again before importing.");
      const version = state.version;
      state.reading = true;
      file.value = "";
      renderImport();
      try {
        const text = await selected.text();
        if (version !== state.version) return;
        state.csv = text;
        state.status = "";
        state.error = "";
        state.invalid = false;
        csv.value = text;
        csv.removeAttribute("aria-invalid");
      } catch {
        if (version === state.version) state.error = "Could not read the selected file.";
      } finally {
        if (version === state.version) {
          state.reading = false;
          renderImport();
        }
      }
    });
  }

  previewImport.addEventListener("click", async () => {
    if (previewImport.disabled || importPreviewing || importImporting) return;
    const targets = ROUTER_OPTIONS.map(([router]) => router).filter((router) => importState(router).csv.trim());
    for (const [router] of ROUTER_OPTIONS) {
      const state = importState(router);
      state.invalid = false;
      state.error = "";
      state.status = "";
      state.previewId = null;
      importControls.get(router).csv.removeAttribute("aria-invalid");
    }
    if (!targets.length) {
      for (const [router] of ROUTER_OPTIONS) {
        const state = importState(router);
        state.invalid = true;
        state.error = "Load a benchmark export or paste its CSV first.";
        importControls.get(router).csv.setAttribute("aria-invalid", "true");
      }
      renderImport();
      importControls.get(ROUTER_OPTIONS[0][0]).csv.focus();
      return;
    }
    importPreviewing = true;
    const versions = new Map();
    for (const router of targets) {
      versions.set(router, ++importState(router).version);
      importState(router).status = "Checking export…";
    }
    renderImport();
    try {
      await Promise.all(targets.map(async (router) => {
        const state = importState(router);
        const version = versions.get(router);
        try {
          const answer = await api.previewFreeModelsImport(router, state.csv,
            {allow_assumed_smart: importAssumedBox.checked});
          if (version !== state.version) return;
          state.previewId = answer.matching > 0 ? answer.preview_id : null;
          state.status = answer.catalog === 0
            ? `Router catalog is empty or unreachable: no routes to match against. Check the connection in Sources. Invalid ${answer.invalid}`
            : answer.matching > 0
            ? `Matching ${answer.matching} · Unmatched ${answer.unmatched} · Invalid ${answer.invalid}`
            : `No matching rows to import. Unmatched ${answer.unmatched} · Invalid ${answer.invalid}`;
        } catch (failure) {
          if (version !== state.version) return;
          state.previewId = null;
          state.status = "";
          state.error = failure.message;
        }
      }));
    } finally {
      importPreviewing = false;
      renderImport();
    }
  });

  importButton.addEventListener("click", async () => {
    if (importButton.disabled || importImporting || importPreviewing) return;
    const targets = ROUTER_OPTIONS.map(([router]) => [router, importState(router)])
      .filter(([, state]) => state.previewId)
      .map(([router, state]) => {
        const previewId = state.previewId;
        state.previewId = null;
        state.error = "";
        state.status = "Importing…";
        return {router, previewId};
      });
    if (!targets.length) return;
    importImporting = true;
    renderImport();
    let changed = false;
    try {
      await Promise.all(targets.map(async ({router, previewId}) => {
        const state = importState(router);
        try {
          const result = await api.importFreeModels(previewId);
          state.status = `Imported ${result.matching} matching rows. Unmatched ${result.unmatched} · Invalid ${result.invalid}. Preview again to import more.`;
          changed = true;
        } catch (failure) {
          state.status = "";
          state.error = failure.message;
        }
      }));
      if (changed) {
        await notifyEligibility();
        await loadStatus();
      }
    } finally {
      importImporting = false;
      renderImport();
    }
  });

  // ----- Custom benchmark -------------------------------------------

  const routeFieldset = el("fieldset", "freemodels-routes");
  const routeLegend = el("legend", "", "Routes");
  const routeList = el("div", "freemodels-route-list");
  const routeFilter = textInput("route_filter", "search");
  routeFilter.placeholder = "Search model, router or provider";
  routeFilter.setAttribute("aria-label", "Filter routes");
  const routeCount = el("span", "freemodels-route-count small muted");
  // Providers switched off here are skipped when no routes are picked by hand.
  const benchOff = new Set();
  const providerRow = el("div", "freemodels-providers");
  providerRow.setAttribute("role", "group");
  providerRow.setAttribute("aria-label", "Providers to benchmark");
  const routeFilterRow = el("div", "freemodels-filter");
  routeFilterRow.append(routeFilter, routeCount);
  const fetchCatalog = actionButton("Fetch catalog", "secondary");
  const disabledLabel = el("label", "freemodels-route");
  const includeDisabled = el("input");
  includeDisabled.type = "checkbox";
  disabledLabel.append(includeDisabled, el("span", "freemodels-route-text", "Include disabled routes (listed only; enable them in their service to test)"));
  const catalogRow = el("div", "connections-actions row");
  catalogRow.append(fetchCatalog, disabledLabel);
  // The FreeLLMAPI dashboard login lets the bridge switch a disabled model on; the password is never read back.
  const adminDetails = el("details", "freemodels-admin");
  const adminEmail = textInput("admin_email", "email");
  adminEmail.placeholder = "Dashboard email";
  adminEmail.autocomplete = "off";
  const adminPassword = textInput("admin_password", "password");
  adminPassword.placeholder = "Dashboard password";
  adminPassword.autocomplete = "new-password";
  const adminSave = actionButton("Save login", "secondary");
  const adminStatus = el("p", "small muted");
  adminStatus.hidden = true;
  let adminLogin = false;
  adminDetails.append(el("summary", "", "FreeLLMAPI dashboard login (to enable disabled routes)"),
    adminEmail, adminPassword, adminSave, adminStatus);
  const sourceLine = el("p", "freemodels-source-line small muted");
  sourceLine.setAttribute("role", "status");
  routeFieldset.tabIndex = -1;
  routeFieldset.append(routeLegend, catalogRow, adminDetails, sourceLine, providerRow, routeFilterRow, routeList);
  let visibleRoutes = 0;

  function renderSources(sources) {
    const list = Array.isArray(sources) ? sources : [];
    sourceLine.textContent = list.map((source) => `${source.router}: ${source.available} available`
      + (source.disabled ? `, ${source.disabled} disabled` : "")
      + (source.available || source.disabled ? "" : " — no routes returned, check the service")).join(" · ");
  }

  function benchProviders() {
    return ROUTER_OPTIONS.filter(([router]) => [...candidatesByKey.values()].some((row) => row.router === router));
  }

  function renderProviderToggles() {
    const buttons = benchProviders().map(([router, label]) => {
      const count = [...candidatesByKey.values()].filter((row) => row.router === router).length;
      const button = el("button", "freemodels-provider-toggle", `${label} (${count})`);
      button.type = "button";
      button.setAttribute("aria-pressed", String(!benchOff.has(router)));
      button.addEventListener("click", () => {
        if (benchOff.has(router)) benchOff.delete(router); else benchOff.add(router);
        button.setAttribute("aria-pressed", String(!benchOff.has(router)));
        invalidateBenchmarkPreview("");
      });
      return button;
    });
    providerRow.replaceChildren(...buttons);
    providerRow.hidden = buttons.length < 2;
  }

  function updateRouteCount(total) {
    routeCount.textContent = total ? `${visibleRoutes} of ${total} routes · ${selectedRoutes.size} selected` : "";
  }

  function renderCandidates() {
    const active = document.activeElement;
    const activeKey = active?.dataset?.routeKey;
    const rows = [...candidatesByKey.values()];
    renderProviderToggles();
    const visible = rows.filter((candidate) => routeMatches(candidate, routeFilter.value));
    visibleRoutes = visible.length;
    updateRouteCount(rows.length);
    if (!rows.length) {
      routeList.replaceChildren(
        el("p", "small muted", "No routes discovered yet. Open a FreeModels source (OmniRoute, FreeLLMAPI, OpenCode, FreeClaudeCode, OpenLLM or 9Router) under Connections, then refresh status."));
      return;
    }
    if (!visible.length) {
      routeList.replaceChildren(el("p", "small muted", "No routes match this filter."));
      return;
    }
    const items = visible.map((candidate) => {
      const key = routesKey(candidate);
      const label = el("label", "freemodels-route");
      const box = el("input");
      box.type = "checkbox";
      box.dataset.routeKey = key;
      box.disabled = !candidate.upstream_id || candidate.available === false;
      box.checked = selectedRoutes.has(key);
      box.addEventListener("change", () => {
        if (box.checked) {
          selectedRoutes.set(key, {router: candidate.router, model_id: candidate.model_id, upstream_id: candidate.upstream_id});
        } else {
          selectedRoutes.delete(key);
        }
        updateRouteCount(candidatesByKey.size);
        invalidateBenchmarkPreview("");
      });
      const text = el("span", "freemodels-route-text");
      const routerLabel = ROUTER_LABELS[candidate.router] ?? candidate.router;
      text.append(el("strong", "", routerLabel + " · " + candidate.model_id),
        el("span", "small muted", [
          candidate.available === false ? "disabled in router" : "",
          candidate.upstream_id ? "upstream " + candidate.upstream_id : "upstream unavailable",
          candidate.tier ? "tier " + candidate.tier : "no tier",
          ({paid: "paid", assumed: "assumed free — may incur charges"})[candidate.pricing]
            ?? (candidate.free_verified ? "free verified" : "pricing unverified"),
          candidate.smart_eligible ? "smart eligible" : "not smart eligible"
        ].filter(Boolean).join(" · ")));
      label.append(box, text);
      if (candidate.available === false && candidate.router === "freellmapi") {
        const enable = actionButton("Enable", "secondary");
        enable.disabled = !adminLogin;
        enable.title = adminLogin ? "Switch this model on in FreeLLMAPI" : "Save the FreeLLMAPI dashboard login first";
        enable.addEventListener("click", async (event) => {
          event.preventDefault();
          if (enable.disabled) return;
          setBusy(enable, true);
          try {
            say(adminStatus, "");
            await api.enableFreeModelsRoute(candidate.router, candidate.model_id);
            await loadStatus();
          } catch (error) {
            adminDetails.open = true;
            say(adminStatus, error.message || "Could not enable the route.");
          } finally {
            setBusy(enable, false);
          }
        });
        label.append(enable);
      }
      return label;
    });
    routeList.replaceChildren(...items);
    if (activeKey) {
      [...routeList.querySelectorAll("input[data-route-key]")]
        .find((node) => node.dataset.routeKey === activeKey)?.focus();
    }
  }
  routeFilter.addEventListener("input", renderCandidates);

  // Optional evidence entry changes eligibility for one discovered route.
  const evidenceForm = el("form", "freemodels-evidence-form");
  evidenceForm.noValidate = true;
  const evidenceRouter = selectInput("router", ROUTER_OPTIONS);
  evidenceRouter.value = "omniroute";
  const evidenceModel = textInput("model_id");
  evidenceModel.placeholder = "model id";
  const evidenceUpstream = textInput("upstream_id");
  evidenceUpstream.placeholder = "upstream id";
  const evidenceTier = selectInput("tier", TIER_OPTIONS);
  evidenceTier.value = "heavy";
  const evidenceUntil = textInput("free_verified_until", "datetime-local");
  const evidenceGrid = el("div", "connections-fields");
  evidenceGrid.append(
    field("Router", evidenceRouter),
    field("Model ID", evidenceModel),
    field("Upstream ID", evidenceUpstream),
    field("Tier", evidenceTier),
    field("Free verified until", evidenceUntil, "Local time. Must be in the future and within seven days."));
  for (const control of [evidenceModel, evidenceUpstream, evidenceUntil]) {
    control.addEventListener("input", () => control.removeAttribute("aria-invalid"));
  }
  evidenceForm.append(evidenceGrid);
  const evidenceStatus = note("small muted");
  evidenceStatus.role = "status";
  const evidenceError = note("small error result-note");
  evidenceError.role = "alert";
  const saveEvidence = actionButton("Save evidence", "secondary", "submit");
  const evidenceActions = el("div", "connections-actions row");
  evidenceActions.append(saveEvidence);
  evidenceForm.append(evidenceStatus, evidenceError, evidenceActions);
  const evidenceDetails = el("details", "freemodels-disclosure");
  evidenceDetails.append(el("summary", "", "Add route evidence (optional)"), evidenceForm);

  evidenceForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (saveEvidence.disabled) return;
    say(evidenceError, "");
    say(evidenceStatus, "");
    for (const control of [evidenceModel, evidenceUpstream, evidenceUntil]) control.removeAttribute("aria-invalid");
    const modelId = evidenceModel.value.trim();
    const upstreamId = evidenceUpstream.value.trim();
    let invalid = null;
    if (!modelId) invalid = [evidenceModel, "Enter the route's model ID."];
    else if (!upstreamId) invalid = [evidenceUpstream, "Enter the route's upstream ID."];
    else if (!evidenceUntil.value) invalid = [evidenceUntil, "Choose when the free verification ends."];
    else {
      const milliseconds = new Date(evidenceUntil.value).getTime();
      if (!Number.isFinite(milliseconds)) invalid = [evidenceUntil, "Choose a valid date and time."];
      else if (Math.floor(milliseconds / 1000) <= Math.floor(Date.now() / 1000)) {
        invalid = [evidenceUntil, "Choose a time in the future."];
      }
    }
    if (invalid) {
      const [control, message] = invalid;
      control.setAttribute("aria-invalid", "true");
      say(evidenceError, message);
      control.focus();
      return;
    }
    const verifiedUntil = Math.floor(new Date(evidenceUntil.value).getTime() / 1000);
    setBusy(saveEvidence, true);
    say(evidenceStatus, "Saving evidence…");
    try {
      await api.putFreeModelsEvidence({
        router: evidenceRouter.value, model_id: modelId, upstream_id: upstreamId,
        tier: evidenceTier.value, free_verified_until: verifiedUntil
      });
      say(evidenceStatus, `Evidence saved for ${modelId}.`);
      await notifyEligibility();
      await loadStatus();
    } catch (failure) {
      say(evidenceStatus, "");
      say(evidenceError, failure.message);
    } finally {
      setBusy(saveEvidence, false);
    }
  });

  function pricingOption(text) {
    const label = el("label", "freemodels-route");
    const box = el("input");
    box.type = "checkbox";
    label.append(box, el("span", "freemodels-route-text", text));
    return {label, box};
  }
  const assume = pricingOption("Benchmark assumed-free routes — may incur charges");
  const assumeSmart = pricingOption("Allow passing assumed-free routes in Smart — may incur charges");
  assumeSmart.box.disabled = true;
  assume.box.addEventListener("change", () => {
    assumeSmart.box.disabled = !assume.box.checked;
    if (!assume.box.checked) assumeSmart.box.checked = false;
    invalidateBenchmarkPreview("Pricing options changed. Preview again.");
  });
  assumeSmart.box.addEventListener("change", () => invalidateBenchmarkPreview("Pricing options changed. Preview again."));
  const capInput = numberInput("max_requests", 2, 200, "");
  capInput.placeholder = "All eligible routes";
  const timeoutInput = numberInput("timeout_seconds", 1, 600, "60");
  const parallelInput = numberInput("parallel", 1, 16, "4");
  const limitFields = el("div", "connections-fields");
  limitFields.append(
    field("Request cap (optional)", capInput, "Leave blank to test all eligible routes, or enter 2 to 200."),
    field("Timeout (seconds)", timeoutInput, "Per request. 1 to 600."),
    field("Parallel routes", parallelInput, "Routes tested at once. 1 to 16. A provider with one account still runs one at a time."));
  const previewBenchmark = actionButton("Preview routing plan", "secondary");
  const startBenchmark = actionButton("Start benchmark", "primary");
  startBenchmark.disabled = true;
  const cancelRun = actionButton("Cancel run", "secondary error");
  cancelRun.disabled = true;
  const benchmarkActions = el("div", "connections-actions row");
  benchmarkActions.append(previewBenchmark, startBenchmark, cancelRun);
  const previewSummary = note("small muted");
  previewSummary.role = "status";
  const previewList = el("ul", "freemodels-preview-list small");
  previewList.hidden = true;
  const benchmarkError = note("small error result-note");
  benchmarkError.role = "alert";
  const runStatus = note("small muted");
  runStatus.role = "status";
  runStatus.tabIndex = -1;
  const runSpinner = el("span", "spinner");
  runSpinner.hidden = true;
  runSpinner.setAttribute("aria-hidden", "true");
  const runIndicator = el("div", "row freemodels-run-indicator");
  runIndicator.hidden = true;
  runIndicator.append(runSpinner, runStatus);
  const runProgress = el("progress", "freemodels-run-progress");
  runProgress.hidden = true;
  runProgress.setAttribute("aria-label", "Benchmark routes tested");
  const runResults = el("ul", "freemodels-results");
  runResults.hidden = true;
  const runError = note("small error result-note");
  runError.role = "alert";

  function invalidateBenchmarkPreview(message = "") {
    benchmarkVersion++;
    const had = Boolean(benchmarkPreviewId);
    benchmarkPreviewId = null;
    startBenchmark.disabled = true;
    if (previewBenchmark.getAttribute("aria-busy") === "true") setBusy(previewBenchmark, false);
    say(benchmarkError, "");
    say(previewSummary, had ? message : "");
    previewList.replaceChildren();
    previewList.hidden = true;
  }

  for (const control of [capInput, timeoutInput, parallelInput]) {
    control.addEventListener("input", () => {
      control.removeAttribute("aria-invalid");
      invalidateBenchmarkPreview("Settings changed. Preview again before starting.");
    });
  }

  function readInteger(input, min, max, label) {
    const text = input.value.trim();
    const value = Number(text);
    if (!/^\d+$/.test(text) || value < min || value > max) {
      input.setAttribute("aria-invalid", "true");
      return {error: `${label} must be a whole number from ${min} to ${max}.`};
    }
    input.removeAttribute("aria-invalid");
    return {value};
  }

  previewBenchmark.addEventListener("click", async () => {
    if (previewBenchmark.disabled) return;
    say(benchmarkError, "");
    const routes = [...selectedRoutes.values()].map(({router, model_id, upstream_id}) => ({router, model_id, upstream_id}));
    const cap = capInput.value === "" && !capInput.validity.badInput
      ? {value: null} : readInteger(capInput, 2, 200, "Request cap");
    if (cap.error) {
      say(benchmarkError, cap.error);
      capInput.focus();
      return;
    }
    const timeout = readInteger(timeoutInput, 1, 600, "Timeout");
    if (timeout.error) {
      say(benchmarkError, timeout.error);
      timeoutInput.focus();
      return;
    }
    const parallel = readInteger(parallelInput, 1, 16, "Parallel routes");
    if (parallel.error) {
      say(benchmarkError, parallel.error);
      parallelInput.focus();
      return;
    }
    const providers = benchProviders().map(([router]) => router);
    const sweep = providers.filter((router) => !benchOff.has(router));
    if (!routes.length && providers.length && !sweep.length) {
      say(benchmarkError, "Turn on at least one provider, or pick routes by hand.");
      return;
    }
    const limited = !routes.length && sweep.length < providers.length;
    benchmarkPreviewId = null;
    startBenchmark.disabled = true;
    previewList.replaceChildren();
    previewList.hidden = true;
    const version = ++benchmarkVersion;
    setBusy(previewBenchmark, true);
    say(previewSummary, "Checking routes…");
    try {
      const answer = await api.previewFreeModelsBenchmark(routes, cap.value, timeout.value, {
        parallel: parallel.value, include_assumed: assume.box.checked, allow_assumed_smart: assumeSmart.box.checked,
        ...(limited ? {routers: sweep} : {})
      });
      if (version !== benchmarkVersion) return;
      benchmarkPreviewId = answer.preview_id;
      const eligible = answer.eligible ?? [];
      const excluded = answer.excluded ?? [];
      const reasons = new Map();
      for (const item of excluded) reasons.set(item.reason, (reasons.get(item.reason) ?? 0) + 1);
      const blockedCount = excluded.filter((item) => item.reason.startsWith("Blocked by router settings")).length;
      const coverage = answer.coverage ?? [];
      const assumedCount = eligible.filter((item) => item.pricing === "assumed").length;
      say(previewSummary, (routes.length ? `Scope: ${routes.length} selected routes. `
        : limited ? `Scope: ${sweep.map((router) => ROUTER_LABELS[router] ?? router).join(", ")} (routes not yet Smart-ready). `
          : "Scope: all providers (routes not yet Smart-ready). ")
        + `${eligible.length} routes scheduled · up to ${answer.max_generation_requests ?? eligible.length * 2} generation requests.`
        + ` Up to ${answer.parallel ?? 4} routes run in parallel; rate-limited or timed-out routes move to the end and retry once.`
        + (answer.deferred ? ` ${answer.deferred} routes deferred by request budget.` : "")
        + (excluded.length ? ` ${excluded.length} routes excluded${blockedCount ? `, including ${blockedCount} blocked by router settings` : ""}.` : "")
        + " This preview itself sent no generation requests; it lists disabled routes the routers expose, but does not enable them or check remaining quota."
        + (assumedCount ? ` ${assumedCount} assumed-free routes may incur charges.` : "")
        + (currentRunState === "running" ? " A run is already active." : ""));
      const items = coverage.map(({label, status, reasons}) => el("li", "",
        `${label}: ${status}${status === "No eligible route" && reasons.length ? ` — ${reasons.join(" ")}` : ""}`));
      if (eligible.length) items.push(el("li", "muted", "Scheduled routes"));
      items.push(...eligible.map((item) => {
        const pricing = item.pricing === "assumed" ? "Assumed free — may incur charges" : "Free verified";
        const purpose = item.benchmark_only ? " · Benchmark only (does not qualify for Smart)" : "";
        const row = el("li", "", `${item.router} · ${item.model_id} · ${pricing}${purpose}`);
        if (item.pricing_source) {
          const source = el("a", "", "OpenRouter pricing · " + new Date(item.pricing_checked_at * 1000).toLocaleDateString());
          source.href = item.pricing_source;
          source.target = "_blank";
          source.rel = "noopener noreferrer";
          row.append(" · ", source);
        }
        return row;
      }));
      if (excluded.length) {
        const details = el("details");
        const list = el("ul", "freemodels-excluded-list");
        list.tabIndex = 0;
        list.setAttribute("aria-label", "Excluded routes");
        list.append(...excluded.map(({router, model_id, reason}) => el("li", "", `${router} · ${model_id} · ${reason}`)));
        const summary = [...reasons].map(([reason, count]) => `${count}: ${reason}`).join(" ");
        details.append(el("summary", "", `Excluded routes (${excluded.length})`), el("p", "muted", summary), list);
        const item = el("li", "");
        item.append(details);
        items.push(item);
      }
      previewList.replaceChildren(...items);
      previewList.hidden = !items.length;
      startBenchmark.disabled = eligible.length === 0 || currentRunState === "running";
    } catch (failure) {
      if (version !== benchmarkVersion) return;
      benchmarkPreviewId = null;
      say(previewSummary, "");
      say(benchmarkError, failure.message);
    } finally {
      if (version === benchmarkVersion) setBusy(previewBenchmark, false);
    }
  });

  function renderRun(snapshot) {
    const {tested, planned, active, limitRouter} = benchmarkProgress(snapshot);
    const limit = limitRouter ? `${limitRouter} limit` : "provider limit";
    const stateNames = {running: "Testing routes", completed: "Completed", cancelled: "Cancelled",
      failed: "Failed", limited: `Stopped on ${limit}`};
    const state = snapshot.state === "running" && snapshot.resume_at
      ? `Paused on ${limit} until ${new Date(snapshot.resume_at * 1000).toLocaleString()}`
      : stateNames[snapshot.state] ?? snapshot.state;
    const status = `${state} · ${tested} of ${planned} routes tested · ${snapshot.attempted} requests used`
      + (snapshot.state === "limited" ? ". Remaining routes were not tested." : "");
    if (runStatus.textContent !== status) say(runStatus, status);
    runIndicator.hidden = false;
    runSpinner.hidden = !active;
    runProgress.hidden = !planned;
    if (planned) {
      runProgress.max = planned;
      runProgress.value = tested;
    }
    const results = snapshot.results ?? [];
    runResults.hidden = !results.length;
    runResults.replaceChildren(...results.map((result) => {
      const item = el("li", "freemodels-result");
      item.toggleAttribute("data-passed", Boolean(result.passed));
      const details = [
        result.router + " · " + result.model_id,
        `tool call ${result.tool_call ? "yes" : "no"}`,
        `tool result ${result.tool_result ? "yes" : "no"}`,
        `${result.attempts} request${result.attempts === 1 ? "" : "s"}`,
        result.first_ms != null ? `first ${Math.round(result.first_ms)} ms` : "",
        result.total_ms != null ? `total ${Math.round(result.total_ms)} ms` : "",
        result.rate_limited ? "rate limited" : "",
        result.requeued ? "requeued" : "",
        result.error ?? ""
      ].filter(Boolean);
      item.append(el("span", "freemodels-result-state", result.passed ? "Passed" : "Failed"),
        el("span", "small muted", details.join(" · ")));
      return item;
    }));
  }

  function applyRunSnapshot(snapshot) {
    currentRunState = snapshot.state;
    renderRun(snapshot);
    const signature = [snapshot.state, snapshot.attempted, snapshot.results?.length ?? 0].join(":");
    if (signature !== lastRunKey) {
      lastRunKey = signature;
      notifyEligibility();
    }
    if (snapshot.state !== "running") {
      if (pollTimer) {
        clearTimeout(pollTimer);
        pollTimer = null;
      }
      cancelRun.disabled = true;
      if (!runFinishedNotified) {
        runFinishedNotified = true;
        void loadStatus();
      }
    } else {
      cancelRun.disabled = false;
    }
  }

  async function pollRun(token) {
    if (token !== pollToken || !runId) return;
    let snapshot;
    try {
      snapshot = await api.getFreeModelsBenchmark(runId);
    } catch (failure) {
      if (token !== pollToken) return;
      say(runError, failure.message);
      pollTimer = setTimeout(() => pollRun(token), POLL_MS);
      return;
    }
    if (token !== pollToken) return;
    say(runError, "");
    applyRunSnapshot(snapshot);
    if (snapshot.state === "running") {
      pollTimer = setTimeout(() => pollRun(token), POLL_MS);
    }
  }

  startBenchmark.addEventListener("click", async () => {
    if (startBenchmark.disabled || !benchmarkPreviewId || currentRunState === "running") return;
    const previewId = benchmarkPreviewId;
    benchmarkPreviewId = null;
    benchmarkVersion++;
    say(benchmarkError, "");
    say(runError, "");
    say(previewSummary, "");
    previewList.replaceChildren();
    previewList.hidden = true;
    setBusy(startBenchmark, true);
    previewBenchmark.disabled = true;
    try {
      const answer = await api.startFreeModelsBenchmark(previewId);
      runId = answer.id;
      lastRunKey = "";
      runFinishedNotified = false;
      currentRunState = "running";
      runResults.replaceChildren();
      runResults.hidden = true;
      cancelRun.disabled = false;
      say(previewSummary, "");
      previewList.replaceChildren();
      previewList.hidden = true;
      runIndicator.hidden = false;
      runSpinner.hidden = false;
      runProgress.hidden = true;
      say(runStatus, "Run started. Waiting for the first result…");
      if (pollTimer) clearTimeout(pollTimer);
      pollTimer = null;
      pollToken++;
      const token = pollToken;
      pollRun(token);
    } catch (failure) {
      say(previewSummary, "");
      say(benchmarkError, failure.message);
    } finally {
      setBusy(startBenchmark, false);
      startBenchmark.disabled = true;
      previewBenchmark.disabled = false;
    }
  });

  cancelRun.addEventListener("click", async () => {
    if (cancelRun.disabled || !runId) return;
    say(runError, "");
    const id = runId;
    setBusy(cancelRun, true);
    try {
      const snapshot = await api.cancelFreeModelsBenchmark(id);
      pollToken++;
      if (pollTimer) {
        clearTimeout(pollTimer);
        pollTimer = null;
      }
      applyRunSnapshot(snapshot);
    } catch (failure) {
      say(runError, failure.message);
    } finally {
      setBusy(cancelRun, false);
      cancelRun.disabled = currentRunState !== "running";
      if (cancelRun.disabled && currentRunState === "cancelled") runStatus.focus();
    }
  });

  const manualRoutes = el("details", "freemodels-disclosure");
  manualRoutes.append(el("summary", "", "Choose specific routes (optional)"), routeFieldset);
  const pricingOptions = el("div", "freemodels-pricing");
  pricingOptions.setAttribute("role", "group");
  pricingOptions.setAttribute("aria-label", "Pricing options");
  pricingOptions.append(assume.label, assumeSmart.label);

  // ----- Status loading and panel assembly ---------------------------

  // The last status is kept in this browser so the panel shows it at once while the fresh one loads.
  const STATUS_KEY = "freemodels-status";
  let lastStatus = null;
  try { lastStatus = JSON.parse(localStorage.getItem(STATUS_KEY)); } catch { /* no saved status */ }
  // Placeholder tiles shaped like the real ones, pulsing, stand in for the tiers and models while the status loads or refreshes.
  function showSkeletons() {
    const tiles = (count) => Array.from({length: count}, () => {
      const tile = el("div", "freemodels-tier freemodels-skeleton");
      tile.append(el("span", "freemodels-skeleton-icon"), el("span", "freemodels-skeleton-name"));
      tile.setAttribute("aria-hidden", "true");
      return tile;
    });
    tiersList.replaceChildren(...tiles(4));
    modelsList.replaceChildren(...tiles(4));
    otherModelsList.replaceChildren(...tiles(2));
    for (const list of [tiersList, modelsList, otherModelsList]) list.setAttribute("aria-busy", "true");
  }

  async function loadStatus() {
    const version = ++statusRequest;
    say(statusError, "");
    if (lastStatus) renderStatus(lastStatus);
    else showSkeletons();
    try {
      const data = await api.getFreeModels(includeDisabled.checked);
      if (version !== statusRequest) return;
      lastStatus = data;
      try { localStorage.setItem(STATUS_KEY, JSON.stringify(data)); } catch { /* storage full or blocked */ }
      renderStatus(data);
      void notifyEligibility(); // the provider pickers read the same availability; keep them in step
    } catch (failure) {
      if (version !== statusRequest) return;
      delete statusError.dataset.hint;
      say(statusError, failure.message);
      if (lastStatus) renderStatus(lastStatus); // keep what was shown before the refresh failed
      else for (const list of [tiersList, modelsList, otherModelsList]) list.replaceChildren();
      if (!lastStatus) {
        badge.textContent = "Status unavailable";
        badge.removeAttribute("data-ready");
      }
    }
  }

  function renderStatus(data) {
    const tiers = Array.isArray(data?.tiers) ? data.tiers : [];
    const tierRank = (choice) => ["extreme", "heavy", "standard", "light"].indexOf(String(choice.id).replace(/^freemodels-/, ""));
    const shownTiers = [...tiers].sort((a, b) => Number(!a.available) - Number(!b.available) || tierRank(a) - tierRank(b));
    statusTiers = tiers;
    statusStrategy = Array.isArray(data?.strategy)
      ? data.strategy.filter((line) => typeof line === "string" && line) : [];
    statusNamedStrategy = Array.isArray(data?.named_strategy)
      ? data.named_strategy.filter((line) => typeof line === "string" && line) : [];
    for (const list of [tiersList, modelsList, otherModelsList]) list.removeAttribute("aria-busy");
    renderChoices(tiersList, shownTiers, "No FreeModels tier status was reported.", "tier");
    const ready = tiers.filter((tier) => tier && tier.available).length;
    badge.toggleAttribute("data-ready", ready > 0);
    badge.textContent = tiers.length ? `${ready} of ${tiers.length} tiers ready` : "No tier status";
    const expired = Number(data?.expired_assignments) || 0;
    // The hint never replaces a real error; it updates or clears itself on each render.
    if (!statusError.textContent || statusError.dataset.hint) {
      say(statusError, expired > 0 ? `${expired} tier assignment${expired === 1 ? "" : "s"} from the benchmark import expired. `
        + "Import the benchmark CSV again under Benchmarks to use them." : "");
      if (expired > 0) statusError.dataset.hint = "expired";
      else delete statusError.dataset.hint;
    }
    const models = Array.isArray(data?.named_models) ? data.named_models : [];
    renderChoices(modelsList, models.filter((item) => item.pinned), "No pinned named model. Pin one from the list below.", "named");
    renderChoices(otherModelsList, models.filter((item) => !item.pinned), "Every named model is pinned.", "named");
    if (routingDialog.open && routingChoice) {
      const updated = (routingKind === "tier" ? tiers : models).find((item) => item && item.id === routingChoice.id);
      if (updated) {
        routingChoice = updated;
        renderRoutingContent(updated, routingKind);
      }
    }
    const candidates = Array.isArray(data?.candidates) ? data.candidates : [];
    candidatesByKey = new Map(candidates
      .filter((row) => row && row.router && row.model_id && row.upstream_id)
      .map((row) => [routesKey(row), row]));
    for (const key of [...selectedRoutes.keys()]) {
      if (!candidatesByKey.has(key)) selectedRoutes.delete(key);
    }
    adminLogin = data?.admin_login === true;
    renderSources(data?.sources);
    renderCandidates();
    invalidateBenchmarkPreview();
  }

  refreshButton.addEventListener("click", async () => {
    if (refreshButton.disabled) return;
    setBusy(refreshButton, true);
    try {
      await loadStatus();
    } finally {
      setBusy(refreshButton, false);
    }
  });

  fetchCatalog.addEventListener("click", async () => {
    if (fetchCatalog.disabled) return;
    setBusy(fetchCatalog, true);
    try { await loadStatus(); } finally { setBusy(fetchCatalog, false); }
  });
  includeDisabled.addEventListener("change", () => void loadStatus());
  adminSave.addEventListener("click", async () => {
    if (adminSave.disabled) return;
    setBusy(adminSave, true);
    say(adminStatus, "");
    try {
      await api.putFreeModelsAdmin(adminEmail.value, adminPassword.value);
      adminPassword.value = "";
      say(adminStatus, "Login saved.");
      await loadStatus();
    } catch (error) {
      say(adminStatus, error.message || "Could not save the login.");
    } finally {
      setBusy(adminSave, false);
    }
  });

  const tabs = new Map();
  const tabPanels = new Map();
  const tabList = el("div", "freemodels-tabs");
  tabList.setAttribute("role", "tablist");
  tabList.setAttribute("aria-label", "FreeModels sections");
  let activeTab = "status";

  function selectTab(key, load = true) {
    if (!tabs.has(key)) return;
    activeTab = key;
    for (const [name, tab] of tabs) {
      const selected = name === key;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      tabPanels.get(name).hidden = !selected;
    }
    onTab?.(key);
    if (key === "status" && load) void loadStatus();
  }

  function addTab(key, label, ...children) {
    const tab = el("button", "freemodels-tab", label);
    tab.type = "button";
    tab.id = "freemodels-tab-" + key;
    tab.setAttribute("role", "tab");
    tab.setAttribute("aria-controls", "freemodels-panel-" + key);
    tab.setAttribute("aria-selected", "false");
    tab.tabIndex = -1;
    tab.addEventListener("click", () => selectTab(key));
    tabs.set(key, tab);
    tabList.append(tab);
    const panel = el("div", "freemodels-panel");
    panel.id = "freemodels-panel-" + key;
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", tab.id);
    panel.hidden = true;
    panel.append(...children);
    tabPanels.set(key, panel);
  }

  tabList.addEventListener("keydown", (event) => {
    const next = nextTab(activeTab, [...tabs.keys()], event.key);
    if (next === null) return;
    event.preventDefault();
    selectTab(next);
    tabs.get(next).focus();
  });

  const optionsBody = el("div", "freemodels-evidence-form");
  optionsBody.append(limitFields, pricingOptions, manualRoutes, evidenceDetails);
  const importBody = el("div", "freemodels-source-body");
  importBody.append(el("p", "connections-hint small muted", "Preview and import both service CSVs together. Imports send no generation requests; successful `ok`/`tools=yes` rows feed Smart routing."),
    importSources, importPricing, importStatus, importError, importActions);
  const runBody = el("div", "freemodels-run");
  runBody.append(optionsBody, benchmarkActions, benchmarkError, previewSummary, previewList, runIndicator, runProgress, runError, runResults);

  function segments(label, items) {
    const bar = el("div", "freemodels-tabs");
    bar.setAttribute("role", "tablist");
    bar.setAttribute("aria-label", label);
    bar.style.setProperty("--tabs", items.length);
    const buttons = new Map();
    const bodies = new Map();
    let current = items[0][0];
    function pick(key) {
      current = key;
      for (const [name, button] of buttons) {
        const on = name === key;
        button.setAttribute("aria-selected", String(on));
        button.tabIndex = on ? 0 : -1;
        bodies.get(name).hidden = !on;
      }
    }
    for (const [key, text, body] of items) {
      const button = el("button", "freemodels-tab", text);
      button.type = "button";
      button.setAttribute("role", "tab");
      button.addEventListener("click", () => pick(key));
      buttons.set(key, button);
      bar.append(button);
      body.classList.add("freemodels-segment");
      bodies.set(key, body);
    }
    bar.addEventListener("keydown", (event) => {
      const next = nextTab(current, [...buttons.keys()], event.key);
      if (next === null) return;
      event.preventDefault();
      pick(next);
      buttons.get(next).focus();
    });
    pick(current);
    const wrap = el("div", "freemodels-segments");
    wrap.append(bar, ...bodies.values());
    return wrap;
  }

  addTab("status", "Status", section("Smart tiers", statusActions, statusNote, statusError, tiersList),
    section("Pinned named models", modelsList), section("Other named models", otherModelsList));
  addTab("benchmark", "Benchmarks", segments("Benchmark sections", [
    ["run", "Run", runBody],
    ["import", "Import", importBody]
  ]));
  addTab("sources", "Sources", sources);
  selectTab("status", false);

  card.append(tabList, ...tabPanels.values(), routingDialog);

  return {
    card,
    show(openSources) {
      selectTab(openSources ? "sources" : "status", false);
      return loadStatus();
    },
    sourceChanged(router) {
      if (!importState(router).reading) invalidateImport(router, "Connection changed. Preview again before importing.");
      invalidateBenchmarkPreview("Sources changed. Preview again before starting.");
      void notifyEligibility();
      void loadStatus();
    }
  };
}
