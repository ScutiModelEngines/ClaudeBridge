import {modelLabel, providerLabel} from "./settings.js";
const panelMarkup = `
  <section class="session-section" aria-labelledby="session-actions-heading">
    <div class="panel-heading row spread">
      <h2 id="session-actions-heading">Session</h2>
      <button type="button" class="icon-button sheet-close" id="close-sheet" aria-label="Close activity panel" autofocus>
        <svg class="icon" aria-hidden="true"><use href="#i-close"/></svg>
      </button>
    </div>
    <div class="env-links session-actions">
      <button type="button" id="action-rename" disabled><svg class="icon" aria-hidden="true"><use href="#i-file"/></svg>Rename session</button>
      <button type="button" id="action-workflow">Task workflow</button>
      <button type="button" data-report="analytics">Session analytics</button>
      <button type="button" data-report="insights">CLI and web analytics</button>
      <button type="button" data-report="diagnostics">Developer diagnostics</button>
      <button type="button" id="action-details" data-report="details"><svg class="icon" aria-hidden="true"><use href="#i-info"/></svg>Session details</button>
      <button type="button" id="share-button"><svg class="icon" aria-hidden="true"><use href="#i-share"/></svg>Share session</button>
      <button type="button" id="action-settings"><svg class="icon" aria-hidden="true"><use href="#i-gear"/></svg>Settings</button>
      <button type="button" id="action-mcp"><svg class="icon" aria-hidden="true"><use href="#i-plug"/></svg>MCP servers</button>
      <button type="button" id="action-providers"><svg class="icon" aria-hidden="true"><use href="#i-key"/></svg>Connections</button>
      <button type="button" id="action-end" disabled><svg class="icon" aria-hidden="true"><use href="#i-close"/></svg>Close session</button>
    </div>
  </section>
  <section class="env-section" aria-labelledby="environment-heading">
    <div class="panel-heading row spread">
      <h2 id="environment-heading">Environment</h2>
      <div class="row">
        <button type="button" class="icon-button" aria-label="Environment settings" title="Environment settings" disabled>
          <svg class="icon" aria-hidden="true"><use href="#i-gear"/></svg>
        </button>
      </div>
    </div>
    <div class="identity">
      <div class="row mono small">
        <svg class="icon" aria-hidden="true"><use href="#i-folder"/></svg>
        <span data-field="folder"></span>
      </div>
      <div class="row wrap small">
        <span class="environment-chip" data-field="provider"></span>
        <span class="environment-chip" data-field="model"></span>
      </div>
      <p class="small muted" data-field="project"></p>
      <p class="small muted">Permission mode: <span data-field="mode"></span></p>
    </div>
    <div class="env-links">
      <div class="row">
        <svg class="icon" aria-hidden="true"><use href="#i-file"/></svg>
        Instructions <span class="small muted end" data-field="instructionCount"></span>
      </div>
      <div class="row">
        <svg class="icon" aria-hidden="true"><use href="#i-file"/></svg>
        Memory <span class="small muted end" data-field="memoryCount"></span>
      </div>
    </div>
  </section>
  <section class="context-section" id="context" aria-labelledby="context-heading">
    <h2 class="context-heading" id="context-heading">Context</h2>
    <p class="small muted" data-field="empty">No data yet</p>
    <div data-field="usage" hidden>
      <div class="row spread wrap">
        <strong class="context-percent number" data-field="percent"></strong>
        <span class="small muted number" data-field="totals"></span>
      </div>
      <div class="context-meter" role="meter" aria-label="Context used" aria-valuemin="0" aria-valuemax="100"></div>
    </div>
    <div class="compact-control">
      <label for="compact">Bridge auto-compact</label>
      <select id="compact" aria-describedby="compact-help">
        <option value="70">At 70%</option>
        <option value="80">At 80%</option>
        <option value="85" selected>At 85%</option>
        <option value="90">At 90%</option>
        <option value="0">Off</option>
      </select>
    </div>
    <p class="small muted" id="compact-help"></p>
    <ul class="categories" aria-label="Context breakdown" hidden></ul>
    <details class="category-group" data-field="instructions" hidden>
      <summary>Instruction files <span class="muted"></span></summary><ul></ul>
    </details>
    <details class="category-group" data-field="memory" hidden>
      <summary>Memory files <span class="muted"></span></summary><ul></ul>
    </details>
    <details class="category-group" data-field="tools" hidden>
      <summary>Tools and skills <span class="muted"></span></summary><ul></ul>
    </details>
    <p class="row small muted compacted" hidden>
      <svg class="icon" aria-hidden="true"><use href="#i-clock"/></svg>
      <span data-field="compacted"></span>
    </p>
  </section>`;

function shortPath(path) {
  const parts = path.split(/[/\\]+/).filter(Boolean);
  if (parts.length <= 3) return path;
  const separator = path.includes("\\") ? "\\" : "/";
  const drive = /^[a-z]:/i.exec(path)?.[0];
  const prefix = drive ? drive + separator : "";
  return `${prefix}…${separator}${parts.slice(-2).join(separator)}`;
}

function tokenCount(tokens, decimals = 1) {
  const kilo = (tokens / 1000).toFixed(decimals);
  return `${decimals ? kilo : Number(kilo)}k`;
}

function fileCount(items) {
  return items ? `${items.length} ${items.length === 1 ? "file" : "files"}` : "Not reported";
}

function updateGroup(group, items, resetOpen) {
  if (resetOpen) group.open = false;
  group.hidden = !items?.length;
  group.querySelector("summary span").textContent = items?.length ? `· ${items.length}` : "";
  group.querySelector("ul").replaceChildren(...(items ?? []).map((item) => {
    const entry = group.ownerDocument.createElement("li");
    entry.textContent = item;
    return entry;
  }));
}

export function initPanel(root, store) {
  root.innerHTML = panelMarkup;
  const get = (selector) => root.querySelector(selector);
  const fields = Object.fromEntries(Array.from(root.querySelectorAll("[data-field]"), (node) => [node.dataset.field, node]));
  const {folder, provider, model, mode, empty, usage, percent, totals, instructionCount, memoryCount,
    instructions, memory, tools, compacted} = fields;
  const meter = get(".context-meter");
  const categories = get(".categories");
  const compact = get("#compact");
  const compactHelp = get("#compact-help");
  const document = root.ownerDocument;
  let previousSession;
  let previousCategories;
  let previousInstructions;
  let previousMemory;
  let previousTools;

  function renderCategories(items) {
    const segments = document.createDocumentFragment();
    const rows = document.createDocumentFragment();
    for (const {name, tokens, percent: share} of items ?? []) {
      const category = name.trim().toLowerCase();
      const segment = document.createElement("span");
      segment.dataset.category = category;
      segment.style.setProperty("--share", `${Math.max(0, Math.min(100, share))}%`);
      segments.append(segment);

      const row = document.createElement("li");
      row.className = "context-category";
      row.dataset.category = category;
      row.innerHTML = '<span class="category-key" aria-hidden="true"></span><span></span><span class="number"></span><span class="number muted"></span>';
      row.children[1].textContent = name;
      row.children[2].textContent = tokenCount(tokens);
      row.children[3].textContent = `${share.toFixed(1)}%`;
      rows.append(row);
    }
    meter.replaceChildren(segments);
    categories.replaceChildren(rows);
    categories.hidden = !items?.length;
  }

  function render() {
    const {activeId, byId} = store.state;
    const session = byId[activeId];
    const {meta, context} = session ?? {};
    const cwd = meta?.cwd ?? "";
    folder.textContent = cwd ? shortPath(cwd) : "No folder selected";
    folder.title = cwd;
    const {providers = []} = store.state;
    provider.textContent = meta?.provider ? providerLabel(meta.provider, providers) : "—";
    model.textContent = meta?.model ? modelLabel(providers, meta.provider, meta.model) : "—";
    mode.textContent = meta?.permission_mode || "—";
    instructionCount.textContent = fileCount(context?.instructions);
    memoryCount.textContent = fileCount(context?.memory_files);

    const hasContext = context?.window > 0;
    empty.hidden = hasContext;
    usage.hidden = !hasContext;
    if (hasContext) {
      percent.textContent = `${context.percent}% used`;
      const windowDecimals = context.window % 1000 ? 1 : 0;
      totals.textContent = `${tokenCount(context.used)} / ${tokenCount(context.window, windowDecimals)} tokens`;
      meter.setAttribute("aria-valuenow", String(Math.max(0, Math.min(100, context.percent))));
    }

    const threshold = meta?.auto_compact === "" ? 85 : meta?.auto_compact ?? 85;
    compact.value = String(threshold);
    compact.disabled = !session;
    compactHelp.textContent = threshold === 0
      ? "Bridge-triggered compaction off; Claude Code may still compact automatically."
      : `Summarizes older messages at ${threshold}% usage.`;

    const items = hasContext ? context.categories : undefined;
    if (items !== previousCategories) {
      renderCategories(items);
      previousCategories = items;
    }
    const sessionChanged = activeId !== previousSession;
    if (sessionChanged || context?.instructions !== previousInstructions) {
      previousInstructions = context?.instructions;
      updateGroup(instructions, previousInstructions, sessionChanged);
    }
    if (sessionChanged || context?.memory_files !== previousMemory) {
      previousMemory = context?.memory_files;
      updateGroup(memory, previousMemory, sessionChanged);
    }
    if (sessionChanged || context?.tools !== previousTools) {
      previousTools = context?.tools;
      updateGroup(tools, previousTools, sessionChanged);
    }
    previousSession = activeId;

    const timestamp = context?.compacted_at;
    compacted.parentElement.hidden = !Number.isFinite(timestamp);
    if (Number.isFinite(timestamp)) {
      const minutes = Math.max(0, Math.floor((Date.now() / 1000 - timestamp) / 60));
      compacted.textContent = minutes === 0
        ? "Compacted just now"
        : `Compacted ${minutes} minute${minutes === 1 ? "" : "s"} ago`;
    }
  }

  compact.addEventListener("change", async () => {
    try { await store.actions.setAutoCompact(Number(compact.value)); }
    catch (error) { render(); compactHelp.textContent = error.message || "Unable to save threshold."; }
  });
  const unsubscribe = store.subscribe(render);
  render();
  return unsubscribe;
}

/* Minimal store for mounting the panel in isolation.
const demo = {meta: {cwd: String.raw`D:\Work\Apps\ClaudeBridge`, provider: "codex", model: "gpt-5.4", permission_mode: "default"},
  context: {used: 79400, window: 128000, percent: 62, categories: [{name: "Messages", tokens: 79400, percent: 62}],
    compacted_at: Date.now() / 1000 - 720}, status: "idle"};
let renderDemo;
const stub = {
  state: {activeId: "demo", byId: {demo}, panelOpen: true},
  subscribe(fn) { renderDemo = fn; return () => { renderDemo = undefined; }; },
  actions: {
    setPanelOpen(open) { stub.state.panelOpen = open; renderDemo?.(); },
    setAutoCompact(percent) { demo.context.auto_compact = percent; renderDemo?.(); }
  }
};
initPanel(document.querySelector(".side-panel"), stub);
*/
