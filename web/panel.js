import {modelLabel, providerLabel} from "./settings.js";
const panelMarkup = `
  <section class="session-section" aria-label="Session actions">
    <details class="session-tools panel-accordion" data-section="tools">
      <summary><span class="accordion-lead" aria-hidden="true"><span class="accordion-glyph"><svg class="icon accordion-state" aria-hidden="true"><use href="#i-bars"/></svg><svg class="icon accordion-tilde" aria-hidden="true"><use href="#i-tilde"/></svg></span><span class="accordion-glyph"><svg class="icon accordion-state" aria-hidden="true"><use href="#i-bars"/></svg><svg class="icon accordion-tilde" aria-hidden="true"><use href="#i-tilde"/></svg></span><span class="accordion-glyph"><svg class="icon accordion-state" aria-hidden="true"><use href="#i-bars"/></svg><svg class="icon accordion-tilde" aria-hidden="true"><use href="#i-tilde"/></svg></span></span><span class="accordion-label">Tools</span><span class="accordion-fill" aria-hidden="true"></span></summary>
      <div class="env-links session-actions">
        <button type="button" id="chat-search-button" aria-controls="chat-search" aria-expanded="false" hidden><svg class="icon" aria-hidden="true"><use href="#i-search"/></svg>Search this chat</button>
        <button type="button" id="action-workflow"><svg class="icon" aria-hidden="true"><use href="#i-list"/></svg>Task workflow</button>
        <button type="button" data-report="analytics"><svg class="icon" aria-hidden="true"><use href="#i-chart"/></svg>Session analytics</button>
        <button type="button" data-report="insights"><svg class="icon" aria-hidden="true"><use href="#i-terminal"/></svg>CLI and web analytics</button>
        <button type="button" data-report="diagnostics"><svg class="icon" aria-hidden="true"><use href="#i-pulse"/></svg>Developer diagnostics</button>
        <button type="button" id="action-details" data-report="details"><svg class="icon" aria-hidden="true"><use href="#i-info"/></svg>Session details</button>
        <button type="button" id="share-button"><svg class="icon" aria-hidden="true"><use href="#i-share"/></svg>Share session</button>
        <button type="button" id="action-settings"><svg class="icon" aria-hidden="true"><use href="#i-gear"/></svg>Settings</button>
        <button type="button" id="action-mcp"><svg class="icon" aria-hidden="true"><use href="#i-plug"/></svg>MCP servers</button>
        <button type="button" id="action-providers"><svg class="icon" aria-hidden="true"><use href="#i-key"/></svg>Connections</button>
        <button type="button" id="action-end" disabled><svg class="icon" aria-hidden="true"><use href="#i-close"/></svg>Close session</button>
      </div>
    </details>
  </section>
  <section class="env-section" aria-labelledby="environment-heading">
    <details class="panel-accordion" data-section="environment">
      <summary id="environment-heading"><span class="accordion-lead" aria-hidden="true"><span class="accordion-glyph"><svg class="icon accordion-state" aria-hidden="true"><use href="#i-bars"/></svg><svg class="icon accordion-tilde" aria-hidden="true"><use href="#i-tilde"/></svg></span><span class="accordion-glyph"><svg class="icon accordion-state" aria-hidden="true"><use href="#i-bars"/></svg><svg class="icon accordion-tilde" aria-hidden="true"><use href="#i-tilde"/></svg></span><span class="accordion-glyph"><svg class="icon accordion-state" aria-hidden="true"><use href="#i-bars"/></svg><svg class="icon accordion-tilde" aria-hidden="true"><use href="#i-tilde"/></svg></span></span><span class="accordion-label">Environment</span><span class="accordion-fill" aria-hidden="true"></span></summary>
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
    </details>
  </section>
  <section class="context-section" id="context" aria-labelledby="context-heading">
    <details class="panel-accordion" data-section="context" open>
      <summary id="context-heading"><span class="accordion-lead" aria-hidden="true"><span class="accordion-glyph"><svg class="icon accordion-state" aria-hidden="true"><use href="#i-bars"/></svg><svg class="icon accordion-tilde" aria-hidden="true"><use href="#i-tilde"/></svg></span><span class="accordion-glyph"><svg class="icon accordion-state" aria-hidden="true"><use href="#i-bars"/></svg><svg class="icon accordion-tilde" aria-hidden="true"><use href="#i-tilde"/></svg></span><span class="accordion-glyph"><svg class="icon accordion-state" aria-hidden="true"><use href="#i-bars"/></svg><svg class="icon accordion-tilde" aria-hidden="true"><use href="#i-tilde"/></svg></span></span><span class="accordion-label">Context</span><span class="accordion-fill" aria-hidden="true"></span></summary>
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
          <option value="30">At 30%</option>
          <option value="35">At 35%</option>
          <option value="40">At 40%</option>
          <option value="45">At 45%</option>
          <option value="50">At 50%</option>
          <option value="55">At 55%</option>
          <option value="60">At 60%</option>
          <option value="65">At 65%</option>
          <option value="70">At 70%</option>
          <option value="75">At 75%</option>
          <option value="80">At 80%</option>
          <option value="85" selected>At 85%</option>
          <option value="90">At 90%</option>
          <option value="95">At 95%</option>
          <option value="100">At 100%</option>
          <option value="0">Off</option>
        </select>
      </div>
      <p class="small muted" id="compact-help"></p>
      <button type="button" class="secondary compact-now" id="compact-now">Compact now</button>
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
    </details>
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
  const actions = get(".session-actions");
  const indicator = root.ownerDocument.createElement("span");
  indicator.className = "session-action-indicator";
  indicator.setAttribute("aria-hidden", "true");
  actions.prepend(indicator);
  let indicatorTarget = null;

  function moveIndicator(button) {
    if (button === indicatorTarget) return;
    indicatorTarget = button;
    if (!button || button.disabled) {
      indicator.classList.remove("visible");
      return;
    }
    const showing = indicator.classList.contains("visible");
    if (!showing) indicator.style.transition = "none";
    indicator.style.transform = `translateY(${button.offsetTop}px)`;
    indicator.style.height = `${button.offsetHeight}px`;
    if (!showing) {
      indicator.getBoundingClientRect();
      indicator.style.transition = "";
    }
    indicator.classList.add("visible");
  }

  actions.addEventListener("pointerover", (event) => {
    if (event.pointerType === "touch") return;
    moveIndicator(event.target.closest("button"));
  });
  actions.addEventListener("pointerleave", () => moveIndicator(null));
  get(".session-tools").addEventListener("toggle", (event) => {
    if (!event.target.open) moveIndicator(null);
  });

  const panelSectionsKey = "bridge-panel-sections";
  let panelSections = {};
  try { panelSections = JSON.parse(localStorage.getItem(panelSectionsKey) ?? "{}") ?? {}; } catch { /* defaults */ }
  function setupAccordion(details) {
    const key = details.dataset.section;
    if (typeof panelSections[key] === "boolean") details.open = panelSections[key];
    const leadGlyphs = [...details.querySelectorAll(".accordion-lead .accordion-glyph")];
    const fill = details.querySelector(".accordion-fill");
    const doc = root.ownerDocument;
    const makeGlyph = () => {
      const glyph = doc.createElement("span");
      glyph.className = "accordion-glyph";
      for (const [cls, href] of [["accordion-state", "#i-bars"], ["accordion-tilde", "#i-tilde"]]) {
        const svg = doc.createElementNS("http://www.w3.org/2000/svg", "svg");
        svg.setAttribute("class", "icon " + cls);
        svg.setAttribute("aria-hidden", "true");
        const use = doc.createElementNS("http://www.w3.org/2000/svg", "use");
        use.setAttribute("href", href);
        svg.append(use);
        glyph.append(svg);
      }
      return glyph;
    };
    while (fill.children.length < 48) fill.append(makeGlyph());
    const fillGlyphs = [...fill.children];
    const allGlyphs = [...leadGlyphs, ...fillGlyphs];
    const reveal = (glyph, delay = 0, duration = 140) => glyph.animate(
      [{opacity: 0, transform: "translateX(-3px)"}, {opacity: 1, transform: "none"}],
      {duration, delay, easing: "ease-out", fill: "backwards"}
    );
    const setGlyph = (glyph, open) => glyph.querySelector(".accordion-state use").setAttribute("href", open ? "#i-bars" : "#i-chevron");
    const setGlyphs = (open) => { for (const glyph of allGlyphs) setGlyph(glyph, open); };
    let busy = false;
    let run = 0;
    let bodyAnimations = [];
    const cancelBody = () => {
      for (const animation of bodyAnimations) animation.cancel();
      bodyAnimations = [];
    };
    const accordionItems = () => {
      const direct = [...details.children].filter((node) => node.tagName !== "SUMMARY" && !node.hidden);
      if (direct.length === 1 && direct[0].classList.contains("session-actions")) {
        return [...direct[0].children].filter((node) => node.tagName === "BUTTON" && !node.hidden);
      }
      if (direct.length === 2 && direct[0].classList.contains("identity") && direct[1].classList.contains("env-links")) {
        return [...direct[0].children, ...direct[1].children];
      }
      return direct;
    };
    const animateBody = (open) => {
      cancelBody();
      const items = accordionItems().filter((item) => item.getClientRects().length);
      const ordered = open ? items : [...items].reverse();
      for (const [index, item] of ordered.entries()) {
        bodyAnimations.push(item.animate(
          open
            ? [{opacity: 0, transform: "translateY(-8px)"}, {opacity: 1, transform: "none"}]
            : [{opacity: 1, transform: "none"}, {opacity: 0, transform: "translateY(-8px)"}],
          {duration: 160, delay: index * 30, easing: open ? "ease-out" : "ease-in", fill: open ? "backwards" : "forwards"}
        ));
      }
      return items.length ? (items.length - 1) * 30 + 160 : 0;
    };
    const summary = details.querySelector("summary");
    setGlyphs(details.open);
    leadGlyphs.forEach((glyph, index) => reveal(glyph, index * 80));
    let hoverTimers = [];
    let hoverLoop = 0;
    const stopHover = () => {
      for (const timer of hoverTimers) clearTimeout(timer);
      hoverTimers = [];
      clearTimeout(hoverLoop);
      hoverLoop = 0;
      for (const glyph of allGlyphs) glyph.classList.remove("tilde");
    };
    const startHover = () => {
      stopHover();
      const visibleFill = Math.max(1, Math.ceil((fill.clientWidth + 3) / 15));
      const glyphs = [...leadGlyphs, ...fillGlyphs.slice(0, visibleFill)];
      const step = 45;
      glyphs.forEach((glyph, index) => {
        hoverTimers.push(setTimeout(() => glyph.classList.add("tilde"), index * step));
      });
      const revertStart = glyphs.length * step + 120;
      glyphs.forEach((glyph, index) => {
        hoverTimers.push(setTimeout(() => glyph.classList.remove("tilde"), revertStart + index * step));
      });
      const done = revertStart + glyphs.length * step;
      hoverLoop = setTimeout(startHover, done + 180);
    };
    summary.addEventListener("pointerenter", (event) => {
      if (event.pointerType !== "touch") startHover();
    });
    summary.addEventListener("pointerleave", stopHover);
    summary.addEventListener("click", (event) => {
      event.preventDefault();
      if (busy) return;
      busy = true;
      const myRun = ++run;
      const open = !details.open;
      if (open) details.open = true;
      const bodyDone = animateBody(open);
      leadGlyphs.forEach((glyph, index) => setTimeout(() => {
        if (run !== myRun) return;
        setGlyph(glyph, open);
        reveal(glyph);
      }, index * 80));
      const fillStart = leadGlyphs.length * 80;
      const visibleFill = Math.max(1, Math.ceil((fill.clientWidth + 3) / 15));
      fillGlyphs.forEach((glyph, index) => {
        if (index < visibleFill) setTimeout(() => {
          if (run !== myRun) return;
          setGlyph(glyph, open);
          reveal(glyph);
        }, fillStart + index * 14);
        else setGlyph(glyph, open);
      });
      const glyphDone = fillStart + visibleFill * 14 + 140;
      setTimeout(() => {
        if (run !== myRun) return;
        if (!open) details.open = false;
        cancelBody();
        busy = false;
        panelSections[key] = open;
        try { localStorage.setItem(panelSectionsKey, JSON.stringify(panelSections)); } catch { /* private mode */ }
      }, Math.max(glyphDone, bodyDone));
    });
    return (open) => {
      run++;
      cancelBody();
      busy = false;
      details.open = open;
      setGlyphs(open);
      panelSections[key] = open;
    };
  }
  const revealSections = new Map([...root.querySelectorAll(".panel-accordion")].map((details) => {
    return [details.dataset.section, setupAccordion(details)];
  }));
  root.addEventListener("reveal-section", (event) => {
    for (const [key, setOpen] of revealSections) setOpen(key === event.detail);
    try { localStorage.setItem(panelSectionsKey, JSON.stringify(panelSections)); } catch { /* private mode */ }
  });
  const fields = Object.fromEntries(Array.from(root.querySelectorAll("[data-field]"), (node) => [node.dataset.field, node]));
  const {folder, provider, model, mode, empty, usage, percent, totals, instructionCount, memoryCount,
    instructions, memory, tools, compacted} = fields;
  const meter = get(".context-meter");
  const categories = get(".categories");
  const compact = get("#compact");
  const compactHelp = get("#compact-help");
  const compactNow = get("#compact-now");
  const document = root.ownerDocument;
  let compacting = false;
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
    compactNow.disabled = !session || compacting;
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
  compactNow.addEventListener("click", async () => {
    compacting = true;
    compactNow.disabled = true;
    try {
      await store.actions.add("/compact", [], true);
      compactHelp.textContent = "Compaction requested.";
    } catch (error) {
      compactHelp.textContent = error.message || "Unable to compact.";
    } finally {
      compacting = false;
      compactNow.disabled = !store.state.byId[store.state.activeId];
    }
  });
  const unsubscribe = store.subscribe(render);
  render();
  return unsubscribe;
}
