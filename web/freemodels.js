// FreeModels under Connections: routing status, service benchmark import and custom benchmark.
import {element as el, setButtonBusy as setBusy} from "./dom.mjs";
import {createRoutingDialog} from "./freemodels-routing.js";
import {activeTierRoutes, benchmarkProgress, importTotals, nextTab, ROUTER_LABELS, routeMatches, statusTotals} from "./freemodels-ui.mjs";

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

  const tiersList = el("div", "freemodels-tiers smart-tier-list");
  const modelsList = el("div", "freemodels-tiers freemodels-named-models");
  const otherModelsList = el("div", "freemodels-tiers freemodels-named-models");
  let statusTiers = [];
  let statusStrategy = [];
  let statusNamedStrategy = [];
  let routingChoice = null;
  let routingKind = null;

  const routing = createRoutingDialog();
  const routingDialog = routing.dialog;
  routingDialog.addEventListener("close", () => {
    routingChoice = null;
    routingKind = null;
  });

  const statusNote = note("small muted");
  statusNote.role = "status";
  const statusError = note("small error result-note");
  statusError.role = "alert";
  const refreshButton = el("button", "connections-button secondary status-refresh");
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
  const refreshLabel = el("span", "status-refresh-label");
  refreshLabel.append(refreshIcon, document.createTextNode("Refresh status"));
  refreshButton.append(refreshLabel, refreshSpinner);

  function statusMetric(label, caption) {
    const node = el("div", "status-metric");
    const value = el("strong", "", "—");
    node.append(el("span", "status-caption", label), value, el("span", "status-caption", caption));
    return {node, value};
  }

  const readyMetric = statusMetric("Smart tiers ready", "Available for Smart routing");
  const routesMetric = statusMetric("Active tier routes", "Qualified routes outside cooldown");
  const pinnedMetric = statusMetric("Pinned models ready", "Available in your model picker");
  const statusMetrics = el("div", "status-metrics");
  statusMetrics.append(readyMetric.node, routesMetric.node, pinnedMetric.node);

  function tierLabel(choice) {
    return choice.label ?? TIER_LABELS[String(choice.id).replace(/^freemodels-/, "")] ?? choice.id;
  }

  function renderRoutingContent(choice, kind) {
    const own = Array.isArray(choice?.strategy) ? choice.strategy.filter((line) => typeof line === "string" && line) : [];
    const strategy = kind === "tier" ? statusStrategy : [...own, ...statusNamedStrategy];
    routing.render(choice, kind, tierLabel(choice), strategy);
  }

  function openRoutingDialog(choice, kind) {
    routingChoice = choice;
    routingKind = kind;
    renderRoutingContent(choice, kind);
    routing.show();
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
      const tierKey = kind === "tier" ? String(choice.id).replace(/^freemodels-/, "") : choice.tier;
      const glyph = tierKey && document.getElementById("i-t-" + tierKey) ? "t-" + tierKey : "plug";
      const mark = document.createElementNS("http://www.w3.org/2000/svg", "svg");
      const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
      mark.setAttribute("class", "icon freemodels-tier-icon");
      mark.setAttribute("aria-hidden", "true");
      use.setAttribute("href", "#i-" + glyph);
      mark.append(use);
      const tierName = kind === "named" && choice.tier ? ` · ${TIER_LABELS[choice.tier] ?? choice.tier}` : "";
      button.title = tierLabel(choice) + tierName + (choice.available ? ": available" : ": unavailable");
      button.addEventListener("click", () => openRoutingDialog(choice, kind));
      const availability = el("span", "tier-status", choice.available ? "Ready" : "Unavailable");
      if (kind === "tier") {
        const routes = activeTierRoutes(choice);
        const first = routes[0];
        const title = el("span", "tier-title");
        title.append(mark, el("span", "", tierLabel(choice)));
        const primary = el("span", "tier-primary");
        const model = el("strong", "", first ? first.model_id.split("/").pop() : "No qualified route");
        if (first) model.title = first.model_id;
        primary.append(el("span", "", first ? "Top qualified route" : "Active routes"), model);
        if (first) primary.append(el("span", "", ROUTER_LABELS[first.router] ?? first.router));
        const footer = el("span", "tier-link");
        footer.append(el("span", "", `${routes.length} route${routes.length === 1 ? "" : "s"}`), el("span", "", "Details ›"));
        button.append(title, availability, primary, footer);
        return button;
      }
      const meta = el("span", "named-meta");
      meta.append(availability, el("span", "", choice.tier ? TIER_LABELS[choice.tier] ?? choice.tier : "Unassigned"));
      copy.append(el("span", "freemodels-tier-name", tierLabel(choice)), meta);
      button.append(mark, copy);
      const tile = el("div", "freemodels-tile");
      tile.append(button, pinToggle(choice));
      return tile;
    }));
  }

  // ----- Service benchmark import -----------------------------------

  const importSources = el("div", "freemodels-import-sources");
  const importTabs = el("div", "freemodels-import-tabs");
  importTabs.setAttribute("role", "tablist");
  importTabs.setAttribute("aria-label", "Benchmark export providers");
  const importRouters = ROUTER_OPTIONS.map(([router]) => router);
  let activeImportRouter = importRouters[0];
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
    const tab = el("button", "freemodels-import-tab");
    tab.type = "button";
    tab.id = "freemodels-import-tab-" + router;
    tab.setAttribute("role", "tab");
    const panel = el("div", "freemodels-import-editor");
    panel.id = "freemodels-import-editor-" + router;
    panel.setAttribute("role", "tabpanel");
    panel.setAttribute("aria-labelledby", tab.id);
    tab.setAttribute("aria-controls", panel.id);
    const loaded = el("span", "", "No export");
    tab.append(el("strong", "", label), loaded);
    tab.addEventListener("click", () => selectImportSource(router));
    panel.append(source);
    importTabs.append(tab);
    importSources.append(panel);
    importControls.set(router, {file, csv, tab, panel, loaded});
  }
  function selectImportSource(router) {
    activeImportRouter = router;
    for (const [key, {tab, panel}] of importControls) {
      const selected = key === router;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      panel.hidden = !selected;
    }
  }
  importTabs.addEventListener("keydown", (event) => {
    const next = nextTab(activeImportRouter, importRouters, event.key);
    if (next === null) return;
    event.preventDefault();
    selectImportSource(next);
    importControls.get(next).tab.focus();
  });
  selectImportSource(activeImportRouter);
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
  const importStatus = note("sr-only");
  importStatus.role = "status";
  const importError = note("small error result-note freemodels-import-notes");
  importError.role = "alert";
  const previewImport = actionButton("Preview import", "secondary");
  const importButton = actionButton("Import matching rows", "primary");
  importButton.disabled = true;
  const importActions = el("div", "connections-actions row");
  importActions.append(previewImport, importButton);
  const importLoaded = el("span", "freemodels-import-chip", `0 of ${importRouters.length} loaded`);
  const importMetrics = el("div", "freemodels-benchmark-metrics");
  const importMetricValues = new Map();
  for (const [kind, label] of [["matching", "Matching"], ["unmatched", "Unmatched"], ["invalid", "Invalid"]]) {
    const tile = el("div", "freemodels-benchmark-stat");
    tile.dataset.kind = kind;
    const value = el("strong", "", "–");
    tile.append(value, el("span", "", label));
    importMetrics.append(tile);
    importMetricValues.set(kind, value);
  }
  const importResults = el("div", "freemodels-import-results");
  const importEmpty = el("p", "freemodels-benchmark-empty", "Load an export, then preview to check which rows match existing routes.");
  let importPreviewing = false;
  let importImporting = false;

  function importState(router) {
    if (!importStates.has(router)) {
      importStates.set(router, {
        csv: "", previewId: null, status: "", error: "", reading: false, invalid: false, version: 0, counts: null, imported: false
      });
    }
    return importStates.get(router);
  }

  function renderImport() {
    const states = ROUTER_OPTIONS.map(([router]) => [router, importState(router)]);
    const reading = states.some(([, state]) => state.reading);
    const status = [];
    const errors = [];
    const results = [];
    let loadedCount = 0;
    for (const [router, label] of ROUTER_OPTIONS) {
      const state = importState(router);
      const {tab, loaded} = importControls.get(router);
      const hasCsv = Boolean(state.csv.trim());
      if (hasCsv) loadedCount++;
      tab.toggleAttribute("data-loaded", hasCsv);
      loaded.textContent = state.reading ? "Reading export…" : hasCsv ? "CSV loaded" : "No export";
      if (state.status) status.push(`${label}: ${state.status}`);
      if (state.error) errors.push(`${label}: ${state.error}`);
      if (!state.status && !state.counts) continue;
      const row = el("div", "freemodels-import-result");
      const detail = el("div");
      detail.append(el("strong", "", label));
      const counts = state.counts;
      if (counts && counts.catalog !== 0) {
        detail.append(el("p", "", `${counts.unmatched} unmatched · ${counts.invalid} invalid`));
        if (state.imported) detail.append(el("p", "", "Preview again to import more."));
        row.append(detail, el("span", "freemodels-import-match", `${counts.matching} ${state.imported ? "imported" : "matching"}`));
      } else {
        detail.append(el("p", "", state.status));
        row.append(detail);
      }
      results.push(row);
    }
    importLoaded.textContent = `${loadedCount} of ${importRouters.length} loaded`;
    const totals = importTotals(states.map(([, state]) => state.counts));
    for (const [kind, element] of importMetricValues) element.textContent = totals ? String(totals[kind]) : "–";
    importResults.replaceChildren(...results);
    importResults.hidden = !results.length;
    importEmpty.hidden = Boolean(results.length || errors.length);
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
    state.counts = null;
    state.imported = false;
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
      state.counts = null;
      state.imported = false;
      importControls.get(router).csv.removeAttribute("aria-invalid");
    }
    if (!targets.length) {
      const state = importState(activeImportRouter);
      const {csv} = importControls.get(activeImportRouter);
      state.invalid = true;
      state.error = "Load a benchmark export or paste its CSV first.";
      csv.setAttribute("aria-invalid", "true");
      renderImport();
      csv.focus();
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
          state.counts = answer;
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
        state.counts = null;
        state.error = "";
        state.status = "Importing…";
        return {router, previewId, version: state.version};
      });
    if (!targets.length) return;
    importImporting = true;
    renderImport();
    let changed = false;
    try {
      await Promise.all(targets.map(async ({router, previewId, version}) => {
        const state = importState(router);
        try {
          const result = await api.importFreeModels(previewId);
          changed = true;
          if (version !== state.version) return;
          state.counts = result;
          state.imported = true;
          state.status = `Imported ${result.matching} matching rows. Unmatched ${result.unmatched} · Invalid ${result.invalid}. Preview again to import more.`;
        } catch (failure) {
          if (version !== state.version) return;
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
  previewList.tabIndex = 0;
  previewList.setAttribute("aria-label", "Routing plan routes");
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
  const metrics = el("div", "freemodels-benchmark-metrics");
  const metricValues = [["tested", "Routes tested"], ["passed", "Passed"], ["failed", "Failed"]].map(([kind, label]) => {
    const metric = el("div", "freemodels-benchmark-stat");
    metric.dataset.kind = kind;
    const value = el("strong", "", "0");
    metric.append(value, el("span", "", label));
    metrics.append(metric);
    return value;
  });

  function updateMetrics(tested, passed, failed) {
    [tested, passed, failed].forEach((count, index) => { metricValues[index].textContent = String(count); });
  }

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
    const {tested, passed, failed, planned, active, limitRouter} = benchmarkProgress(snapshot);
    updateMetrics(tested, passed, failed);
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
      item.toggleAttribute("data-deferred", Boolean(result.rate_limited || result.requeued));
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
      const outcome = result.rate_limited ? "Limited" : result.requeued ? "Requeued" : result.passed ? "Passed" : "Failed";
      item.append(el("span", "freemodels-result-state", outcome),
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
      updateMetrics(0, 0, 0);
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
    const models = Array.isArray(data?.named_models) ? data.named_models : [];
    const tierRank = (choice) => ["extreme", "heavy", "standard", "light"].indexOf(String(choice.id).replace(/^freemodels-/, ""));
    const shownTiers = [...tiers].sort((a, b) => Number(!a.available) - Number(!b.available) || tierRank(a) - tierRank(b));
    statusTiers = tiers;
    statusStrategy = Array.isArray(data?.strategy)
      ? data.strategy.filter((line) => typeof line === "string" && line) : [];
    statusNamedStrategy = Array.isArray(data?.named_strategy)
      ? data.named_strategy.filter((line) => typeof line === "string" && line) : [];
    for (const list of [tiersList, modelsList, otherModelsList]) list.removeAttribute("aria-busy");
    renderChoices(tiersList, shownTiers, "No FreeModels tier status was reported.", "tier");
    const totals = statusTotals(tiers, models);
    readyMetric.value.textContent = `${totals.ready} / ${totals.tiers}`;
    routesMetric.value.textContent = String(totals.routes);
    pinnedMetric.value.textContent = `${totals.pinnedReady} / ${totals.pinned}`;
    badge.toggleAttribute("data-ready", totals.ready > 0);
    badge.textContent = tiers.length ? `${totals.ready} of ${totals.tiers} tiers ready` : "No tier status";
    const expired = Number(data?.expired_assignments) || 0;
    // The hint never replaces a real error; it updates or clears itself on each render.
    if (!statusError.textContent || statusError.dataset.hint) {
      say(statusError, expired > 0 ? `${expired} tier assignment${expired === 1 ? "" : "s"} from the benchmark import expired. `
        + "Import the benchmark CSV again under Benchmarks to use them." : "");
      if (expired > 0) statusError.dataset.hint = "expired";
      else delete statusError.dataset.hint;
    }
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

  const importBody = el("div", "freemodels-import");
  const runBody = el("div", "freemodels-run");
  function benchmarkSection(title, description, ...children) {
    const body = el("section", "freemodels-benchmark-card");
    body.append(el("h4", "", title));
    if (description) body.append(el("p", "freemodels-benchmark-description", description));
    body.append(...children);
    return body;
  }
  const importIntro = el("div", "freemodels-benchmark-intro");
  importIntro.append(el("h3", "", "Import benchmark results"), el("p", "small muted", "Review service CSV exports and qualify matching routes for Smart routing."));
  const exportsCard = benchmarkSection("Benchmark exports", "Select a provider to load a file or paste CSV. You can preview multiple exports together.", importTabs, importSources);
  const exportsHead = el("div", "freemodels-import-header");
  exportsHead.append(exportsCard.firstChild, importLoaded);
  exportsCard.prepend(exportsHead);
  const importReview = el("div", "freemodels-benchmark-column");
  importReview.append(benchmarkSection("Import preview", "Matching rows can be imported. Unmatched and invalid rows are skipped.", importMetrics, importResults, importEmpty, importStatus, importError, importActions),
    benchmarkSection("Pricing safety", "Verified-free evidence is preferred. Imports send no generation requests.", importPricing));
  const importGrid = el("div", "freemodels-import-grid");
  importGrid.append(exportsCard, importReview);
  importBody.append(importIntro, importGrid);
  renderImport();
  const intro = el("div", "freemodels-benchmark-intro");
  intro.append(el("h3", "", "Model benchmark"),
    el("p", "small muted", "Test tool compatibility and qualify free routes for Smart routing."));
  const setup = el("div", "freemodels-benchmark-column");
  setup.append(benchmarkSection("Run configuration", "Choose the request budget and execution limits.", limitFields),
    benchmarkSection("Route selection", "All eligible providers are included by default.", manualRoutes, evidenceDetails),
    benchmarkSection("Pricing safety", "Verified-free routes are the default.", pricingOptions));
  const output = el("div", "freemodels-benchmark-column");
  const planEmpty = el("p", "freemodels-benchmark-empty plan-empty", "Preview your routing plan to see scheduled models and request budget.");
  const resultsEmpty = el("p", "freemodels-benchmark-empty results-empty", "Run a benchmark to see compatibility and response times.");
  output.append(benchmarkSection("Routing plan", "", benchmarkActions, benchmarkError, previewSummary, planEmpty, previewList),
    benchmarkSection("Benchmark results", "Tool call and tool result checks, per route.", metrics, runIndicator, runProgress, runError, resultsEmpty, runResults));
  const grid = el("div", "freemodels-benchmark-grid");
  grid.append(setup, output);
  runBody.append(intro, grid);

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

  function statusBlock(title, description, ...children) {
    const block = section(title, el("p", "status-caption", description), ...children);
    block.classList.add("status-block");
    return block;
  }
  const statusIntro = el("div", "status-intro");
  const statusCopy = el("div");
  statusCopy.append(el("h3", "", "Routing status"), el("p", "small muted", "Review available Smart tiers and manage named models."));
  statusIntro.append(statusCopy, refreshButton);
  const namedGrid = el("div", "named-grid");
  namedGrid.append(statusBlock("Pinned named models", "Quick access in your chat model picker.", modelsList),
    statusBlock("Other named models", "Inspect routing or pin a model for quick access.", otherModelsList));
  const statusBody = el("div", "freemodels-status");
  statusBody.append(statusIntro, statusMetrics,
    statusBlock("Smart tiers", "Choose a tier to inspect route priority and routing strategy.", statusNote, statusError, tiersList), namedGrid);
  addTab("status", "Status", statusBody);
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
