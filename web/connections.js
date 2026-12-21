// The Connections modal (#providers, #providers/<id>): one place to set up each provider.
import {element as el, highlighter, pageHead, setButtonBusy as setBusy} from "./dom.mjs";
import {initFreeModels} from "./freemodels.js";
import {buildSources} from "./freemodels-sources.js";
import {providerGroup, providerRank} from "./settings.js";

const TIER_FIELDS = [["haiku", "Light"], ["sonnet", "Standard"], ["opus", "Heavy"], ["fable", "Extreme"]];
const LOGIN_POLL_MS = 2000;
const PICKERS = ["openai", "anthropic", "deepseek", "minimax"]; // API providers whose tier models are picked from their catalog

// The action buttons are icon buttons in the corner of the first section; the name is the tooltip, the result goes to the footer.
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", "#i-" + name);
  svg.append(use);
  return svg;
}

function actionButton(label, className, type = "button", glyph = "check") {
  const button = el("button", "icon-button connections-button " + className);
  button.type = type;
  button.title = button.ariaLabel = label;
  const spinner = el("span", "spinner");
  spinner.hidden = true;
  button.append(icon(glyph), spinner); // while busy the spinner takes the icon's place
  return button;
}

const NO_CATALOG = {
  codex: "Codex has not cached a model list yet. Open Codex once, then refresh.",
  claude: "No model list: save an Anthropic API key in the Anthropic API connection.",
  anthropic: "No model list: save the API key first.",
  openai: "No model list: save the API key first.",
  deepseek: "No model list: save the API key first.",
  minimax: "MiniMax publishes no model list: only the shipped models are offered.",
};
const SOURCES_NOTE = "Save a separate server URL and API key for each source you use.";
// A standing note of a panel (for example "no model list") shows in the footer while that panel is open.
function standing(card, result, text) {
  card.standing = text || "";
  if (!card.isConnected) return;
  result.classList.remove("error");
  say(result, card.standing);
}
function report(result, _button, text, error = false) {
  result.classList.toggle("error", error);
  say(result, text);
}

const DISMISSED = "connections-dismissed-updates";
const dismissed = () => { try { return JSON.parse(localStorage.getItem(DISMISSED)) ?? []; } catch { return []; } };

let fieldCount = 0;
function field(label, input, hint) {
  const wrap = el("div", "connections-field");
  const id = input.id || "connections-field-" + ++fieldCount;
  input.id = id;
  const name = el("label", "connections-label", label);
  name.htmlFor = id;
  wrap.append(name, input);
  if (hint) {
    const note = el("span", "connections-hint small muted", hint);
    note.id = id + "-hint";
    input.setAttribute("aria-describedby", note.id);
    wrap.append(note);
  }
  return wrap;
}

function section(title, ...children) {
  const wrap = el("section", "connections-section");
  wrap.append(el("h4", "", title), ...children);
  return wrap;
}

function textInput(name, value = "", type = "text") {
  const input = el("input");
  input.type = type;
  input.name = name;
  input.value = value;
  input.autocomplete = "off";
  input.spellcheck = false;
  return input;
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

const statusText = (provider) => provider.kind === "claude" ? "Built in"
  : provider.ready ? "Ready" : provider.kind === "codex" ? "Not signed in" : "Not set up";

const selectedId = () => location.hash.split("/")[1] ?? "";

export function initConnections({api, root, refreshProviders, askConfirm}) {
  const head = pageHead("connections-head", "Connections");
  const title = head.querySelector("h2");
  const setTitle = (name) => {
    title.textContent = name ? `Connections | ${name}` : "Connections";
  };
  const error = note("small error result-note");
  error.role = "alert";
  const loading = note("small muted");
  loading.role = "status";
  const nav = el("nav", "connections-list");
  nav.setAttribute("aria-label", "Connection sections");
  // The same sliding highlight as the side panel: it follows the pointer and rests on the open section.
  const {move: moveIndicator, node: indicator} = highlighter(nav, "connections-indicator");
  const restIndicator = () => moveIndicator(nav.querySelector("[aria-current]"));
  nav.addEventListener("pointerover", (event) => {
    const button = event.target.closest("button");
    if (event.pointerType !== "touch" && button) moveIndicator(button); // a gap keeps the last highlight
  });
  nav.addEventListener("pointerleave", restIndicator);
  const detail = el("div", "connections-detail");
  const layout = el("div", "connections-layout");
  // Desktop only: the rail shrinks to the status dots; the choice is kept between visits.
  const side = el("div", "connections-side");
  const toggle = el("button", "connections-toggle");
  toggle.type = "button";
  const setCollapsed = (collapsed) => {
    layout.toggleAttribute("data-collapsed", collapsed);
    toggle.setAttribute("aria-expanded", String(!collapsed));
    // The chevron points right; CSS turns it left while expanded.
    const chevron = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
    chevron.setAttribute("class", "icon");
    chevron.setAttribute("aria-hidden", "true");
    use.setAttribute("href", "#i-chevron");
    chevron.append(use);
    toggle.replaceChildren(chevron, ...(collapsed ? [] : [el("span", "", "Collapse")]));
    toggle.title = toggle.ariaLabel = collapsed ? "Expand sections" : "Collapse sections";
    // Row sizes change: drop the cached highlight so it re-measures instead of keeping the old box.
    indicator.remove();
    restIndicator();
  };
  toggle.addEventListener("click", () => {
    const collapsed = !layout.hasAttribute("data-collapsed");
    setCollapsed(collapsed);
  });
  // Footer row of the modal: collapse control on the left, connection info on the right.
  const footer = el("div", "connections-footer");
  const info = infoPopover();
  const status = el("span", "connections-status");
  const message = note("small result-note connections-message");
  message.role = "status";
  const end = el("div", "connections-footer-end");
  end.append(message, info.node, status);
  footer.append(toggle, end);
  side.append(nav);
  layout.append(side, detail, footer);
  setCollapsed(true); // always starts collapsed
  root.replaceChildren(head, error, loading, layout);

  let providers = [];
  let freeModels = null;
  const panels = new Map(); // one built form per provider, so typing survives a look at another one
  const sources = el("div", "freemodels-source-body freemodels-sources");
  let sourceView;
  const FREEMODELS = "freemodels";
  const isSource = (provider) => provider.kind === "router";
  const isFreeModels = (id) => id === FREEMODELS || id === "learning";

  // Shown instead of the status dot while the rail is collapsed.
  const railIcon = (id) => {
    const node = el("span", "connections-icon");
    if (!document.getElementById("i-p-" + id)) return node;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
    svg.setAttribute("class", "icon");
    svg.setAttribute("aria-hidden", "true");
    use.setAttribute("href", "#i-p-" + id);
    svg.append(use);
    node.append(svg);
    return node;
  };

  function renderList(current) {
    const focusedId = nav.contains(document.activeElement) ? document.activeElement.dataset.id : undefined;
    const free = el("button", "connections-item connections-item-featured");
    free.type = "button";
    free.dataset.id = FREEMODELS;
    // Online while at least one of its sources is set up.
    free.toggleAttribute("data-ready", providers.some((provider) => isSource(provider) && provider.ready));
    if (isFreeModels(current)) free.setAttribute("aria-current", "page");
    free.title = "FreeModels";
    free.append(railIcon("freemodels"), el("span", "connections-name", "FreeModels"));
    free.addEventListener("click", () => { location.hash = "#providers/" + FREEMODELS; });
    const buttons = [free];
    const rows = providers.filter((provider) => !isSource(provider)).sort((a, b) => providerRank(a.id) - providerRank(b.id));
    for (const [index, provider] of rows.entries()) {
      // A gap between the groups, the same as in the model picker.
      if (providerGroup(provider.id) !== providerGroup(rows[index - 1]?.id ?? "freemodels")) buttons.push(el("span", "connections-gap"));
      const button = el("button", "connections-item");
      button.type = "button";
      button.dataset.id = provider.id;
      button.toggleAttribute("data-ready", provider.ready);
      if (provider.id === current) button.setAttribute("aria-current", "page");
      button.title = provider.name;
      button.append(railIcon(provider.id), el("span", "connections-name", provider.name));
      button.addEventListener("click", () => { location.hash = "#providers/" + provider.id; });
      buttons.push(button);
    }
    nav.replaceChildren(...buttons);
    if (!nav.matches(":hover")) restIndicator();
    if (focusedId) [...nav.children].find((node) => node.dataset.id === focusedId)?.focus();
  }

  function panelFor(provider) {
    if (!panels.has(provider.id)) panels.set(provider.id, buildPanel(provider));
    return panels.get(provider.id).card;
  }

  function render() {
    if (!providers.length) return;
    say(message, "");
    const picked = providers.find(({id}) => id === selectedId());
    const sourceLink = picked != null && isSource(picked);
    if (!picked || isFreeModels(selectedId()) || sourceLink) {
      renderList(FREEMODELS);
      freeModels ??= initFreeModels({api, refreshProviders, sources, onTab(key) {
        // The Sources hint is the standing footer message while that tab is open.
        message.classList.remove("error");
        say(message, key === "sources" ? SOURCES_NOTE : "");
      }});
      if (!sourceView) sourceView = buildSources(sources, providers.filter(isSource), panelFor);
      if (sourceLink) sourceView.select(picked.id);
      if (detail.firstElementChild !== freeModels.card) detail.replaceChildren(freeModels.card);
      freeModels.show(sourceLink);
      setTitle("FreeModels");
      info.set(freeModels.card.dataset.info);
      status.replaceChildren(...(freeModels.card.badge ? [freeModels.card.badge] : []));
      return;
    }
    const current = picked;
    renderList(current.id);
    detail.replaceChildren(panelFor(current));
    message.classList.remove("error");
    say(message, panelFor(current).standing);
    setTitle(current.name);
    info.set(panelFor(current).dataset.info);
    status.replaceChildren(panelFor(current).badge);
  }

  // After a change the status dots and the model menus of the chat must follow.
  async function update(row) {
    providers = providers.map((provider) => provider.id === row.id ? {...provider, ...row} : provider);
    const updated = providers.find((provider) => provider.id === row.id);
    if (updated) panels.get(row.id)?.sync(updated);
    if (isSource(row)) {
      sourceView?.sync(providers);
      freeModels?.sourceChanged(row.id);
      renderList(nav.querySelector("[aria-current]")?.dataset.id);
      return;
    }
    renderList(nav.querySelector("[aria-current]")?.dataset.id);
    await refreshProviders?.();
  }

  // Buttons that belong together; the toolbar spaces the groups apart.
  const group = (...buttons) => { const node = el("span", "connections-group"); node.append(...buttons); return node; };

  function testControls(provider, actions, result) {
    const test = actionButton("Test connection", "secondary", "button", "pulse");
    const source = isSource(provider);
    test.title = source ? "Checks the saved model list without sending a generation request."
      : "Sends one short request; it costs a few tokens.";
    test.addEventListener("click", async () => {
      setBusy(test, true);
      say(result, "");
      report(result, test, "Testing…");
      try {
        if (source) {
          const {models} = await api.listModels(provider.id);
          report(result, test, `Connected. ${models.length} model IDs listed.`);
        } else {
          const answer = await api.testRoute(provider.id, "sonnet");
          report(result, test, answer.message, !answer.ok);
        }
      } catch (failure) {
        report(result, test, failure.message, true);
      } finally {
        setBusy(test, false);
      }
    });
    actions.append(test);
    return test;
  }

  function tierGrid(provider) {
    const grid = el("div", "connections-tiers");
    const list = el("datalist");
    list.id = "connections-models-" + provider.id;
    // Codex and Claude pick from the models of their catalog; the other providers take any id.
    const pick = provider.kind === "codex" || provider.kind === "claude" || PICKERS.includes(provider.id);
    const inputs = {};
    for (const [id, label] of TIER_FIELDS) {
      if (pick) {
        inputs[id] = el("select");
        inputs[id].name = id;
        inputs[id].append(new Option(provider[id] ?? "", provider[id] ?? ""));
      } else {
        inputs[id] = textInput(id, provider[id] ?? "");
        inputs[id].setAttribute("list", list.id);
      }
      grid.append(field(label, inputs[id]));
    }
    grid.append(list);
    let catalog = {models: [], old: [], recommended: {}};
    const own = provider.kind === "codex" || provider.kind === "claude";
    // A select lists the current models, then the old ones apart. The model it holds is always listed.
    const fillOptions = () => {
      const all = [...catalog.models, ...(catalog.old ?? [])];
      if (!pick) return list.replaceChildren(...all.map((model) => new Option(model)));
      for (const [id] of TIER_FIELDS) {
        const current = inputs[id].value;
        const option = (model) => new Option(catalog.recommended?.[id] === model ? model + " (recommended)" : model, model);
        const older = new Set(own ? [] : catalog.old ?? []); // Codex and Claude list current models only
        const now = [...new Set([...(current && !older.has(current) ? [current] : []), ...catalog.models])];
        // A blank separator sets the old models apart. Not an optgroup (the menu merges its items on hover), and not a styled disabled option (the select then stops repainting its chosen value).
        const gap = el("hr");
        gap.className = "connections-option-gap";
        inputs[id].replaceChildren(...now.map(option), ...(older.size ? [gap, ...[...older].map(option)] : []));
        inputs[id].value = current;
      }
    };
    const suggest = (models) => {
      catalog = Array.isArray(models) ? {models} : models;
      const clean = snapshot() === base;
      fillOptions();
      // An empty tier shows the list's first model; that is the starting state, not a change.
      if (clean) { base = snapshot(); changed(); }
    };
    const values = () => Object.fromEntries(TIER_FIELDS
      .map(([id]) => [id, inputs[id].value.trim()]).filter(([, value]) => value));
    const fill = (row) => {
      for (const [id] of TIER_FIELDS) {
        if (pick && row[id] && ![...inputs[id].options].some((option) => option.value === row[id])) {
          inputs[id].prepend(new Option(row[id]));
        }
        inputs[id].value = row[id] ?? "";
      }
      base = snapshot();
      refresh();
      changed();
    };
    // Whether a tier differs from the last saved or loaded state, so "Save models" shows only then.
    const snapshot = () => JSON.stringify(values());
    let base = snapshot();
    // Puts the tiers back to the last saved or loaded models.
    const revert = () => {
      const saved = JSON.parse(base);
      for (const [id] of TIER_FIELDS) {
        const model = saved[id] ?? "";
        if (pick && model && ![...inputs[id].options].some((option) => option.value === model)) inputs[id].prepend(new Option(model));
        inputs[id].value = model;
        inputs[id].dispatchEvent(new Event(pick ? "change" : "input", {bubbles: true}));
      }
    };
    let changed = () => {};
    // A newer version of a tier's model is only offered beside the field; the person decides to use it.
    let newer = {};
    const offers = {};
    function refresh() {
      for (const [id] of TIER_FIELDS) {
        offers[id]?.remove();
        delete offers[id];
        const model = newer[id];
        const key = `${provider.id}:${id}:${model}`;
        if (!model || inputs[id].value.trim() === model || dismissed().includes(key)) continue;
        const offer = el("div", "connections-offer");
        const button = (text, title) => {
          const node = el("button", "connections-update small", text);
          node.type = "button";
          node.title = title;
          return node;
        };
        // The link and Apply select the model; saving still applies it. Disregard hides this offer for good.
        const apply = () => {
          if (pick && ![...inputs[id].options].some((option) => option.value === model)) inputs[id].prepend(new Option(model));
          inputs[id].value = model;
          // The event makes the select repaint its shown value (a bare .value set left the old text) and refreshes the offers.
          inputs[id].dispatchEvent(new Event(pick ? "change" : "input", {bubbles: true}));
        };
        const link = button(`Newer version: ${model}`, "Use this model for the tier. Save models to apply it.");
        const use = button("Apply", "Use this model for the tier. Save models to apply it.");
        const skip = button("Disregard", "Stop offering this version.");
        link.addEventListener("click", apply);
        use.addEventListener("click", apply);
        skip.addEventListener("click", () => { localStorage.setItem(DISMISSED, JSON.stringify([...dismissed(), key])); refresh(); });
        offer.append(link, use, skip);
        offers[id] = offer;
        inputs[id].closest(".connections-field").append(offer);
      }
    }
    for (const [id] of TIER_FIELDS) inputs[id].addEventListener(pick ? "change" : "input", () => { refresh(); changed(); });
    const recommend = (updates) => { newer = updates ?? {}; refresh(); };
    return {grid, suggest, values, fill, recommend, dirty: () => snapshot() !== base, revert, watch: (fn) => { changed = fn; }};
  }

  // Asks the catalog again (the server drops its cached list) and hands the answer to `apply`.
  function refreshButton(provider, result, apply) {
    const button = actionButton("Refresh models: check the model catalog again", "secondary", "button", "retry");
    button.addEventListener("click", async () => {
      setBusy(button, true);
      report(result, button, "Checking the model catalog…");
      try {
        const data = await api.modelUpdates(provider.id, true);
        apply(data);
        if (data.checked === false) report(result, button, NO_CATALOG[provider.id] ?? "Could not read the model catalog.", true);
        else report(result, button, "Model catalog checked.");
      } catch (failure) {
        report(result, button, failure.message, true);
      } finally {
        setBusy(button, false);
      }
    });
    return button;
  }

  function codexPanel(provider, card, result) {
    const signIn = actionButton(provider.ready ? "Sign in again" : "Sign in with ChatGPT",
      provider.ready ? "secondary" : "primary", "button", "key");
    const tiers = tierGrid(provider);
    tiers.suggest(provider);
    api.modelUpdates(provider.id).then((data) => apply(data), () => {});
    const save = actionButton("Save models", provider.ready ? "primary" : "secondary", "submit", "check");
    const actions = el("div", "connections-toolbar");
    const undo = actionButton("Revert the tier models", "secondary", "button", "undo");
    undo.addEventListener("click", tiers.revert);
    const account = group(signIn);
    actions.append(group(save, undo), account);
    const syncSave = () => { save.hidden = undo.hidden = !tiers.dirty(); };
    tiers.watch(syncSave);
    syncSave();
    testControls(provider, account, result);
    const apply = (data) => {
      tiers.suggest(data.models?.length ? data : provider);
      tiers.recommend(data.updates);
      standing(card, result, data.checked === false ? NO_CATALOG[provider.id] : "");
    };
    actions.append(group(refreshButton(provider, result, apply)));

    // The sign-in happens in the browser tab Codex opens: ask until the bridge has the login, or Codex has ended.
    async function waitForLogin() {
      setBusy(signIn, true);
      report(result, signIn, "Finish the sign-in in the browser tab that opened.");
      let row = null;
      while (card.isConnected || !row) {
        await new Promise((resolve) => setTimeout(resolve, LOGIN_POLL_MS));
        row = (await api.listConnections()).providers.find(({id}) => id === "codex");
        if (!row.signing_in) break;
      }
      setBusy(signIn, false);
      report(result, signIn, row?.ready ? "Signed in." : "Sign-in did not finish.", !row?.ready);
      if (row) await update(row);
    }

    const fail = (failure) => {
      setBusy(signIn, false);
      report(result, signIn, failure.message, true);
    };
    signIn.addEventListener("click", async () => {
      setBusy(signIn, true);
      try {
        await api.codexLogin();
        await waitForLogin();
      } catch (failure) {
        fail(failure);
      }
    });
    card.addEventListener("submit", (event) => {
      event.preventDefault();
      if (save.disabled || save.hidden) return;
      setBusy(save, true);
      (async () => {
        try {
          const row = await api.saveConnection("codex", tiers.values());
          tiers.fill(row);
          report(result, save, "Saved. New sessions use these models.");
          await update(row);
        } catch (failure) {
          report(result, save, failure.message, true);
        } finally {
          setBusy(save, false);
        }
      })();
    });
    const tierSection = section("Tier models",
      el("p", "connections-hint small muted", "The model each tier uses in bridge sessions."), tiers.grid);
    tierSection.append(actions);
    card.append(tierSection);
    if (provider.signing_in) waitForLogin().catch(fail);
  }

  function claudePanel(provider, card, result) {
    card.dataset.info = "Claude Code uses its own sign-in. To sign in or change the account, run claude in a terminal and type /login.";
    const signIn = actionButton("Sign in again", "secondary", "button", "key");
    signIn.title = "Opens a terminal tab that runs claude /login.";
    const tiers = tierGrid(provider);
    tiers.suggest(provider);
    api.modelUpdates(provider.id).then((data) => apply(data), () => {});
    const save = actionButton("Save models", "primary", "submit", "check");
    const actions = el("div", "connections-toolbar");
    const undo = actionButton("Revert the tier models", "secondary", "button", "undo");
    undo.addEventListener("click", tiers.revert);
    const account = group(signIn);
    actions.append(group(save, undo), account);
    const syncSave = () => { save.hidden = undo.hidden = !tiers.dirty(); };
    tiers.watch(syncSave);
    syncSave();
    testControls(provider, account, result);
    const apply = (data) => {
      tiers.suggest(data.models?.length ? data : provider);
      tiers.recommend(data.updates);
      standing(card, result, data.checked === false ? NO_CATALOG[provider.id] : "");
    };
    actions.append(group(refreshButton(provider, result, apply)));
    signIn.addEventListener("click", async () => {
      setBusy(signIn, true);
      try {
        await api.claudeLogin();
        report(result, signIn, "Finish the sign-in in the terminal tab that opened.");
      } catch (failure) {
        report(result, signIn, failure.message, true);
      } finally {
        setBusy(signIn, false);
      }
    });
    card.addEventListener("submit", (event) => {
      event.preventDefault();
      if (save.disabled || save.hidden) return;
      setBusy(save, true);
      (async () => {
        try {
          const row = await api.saveConnection("claude", tiers.values());
          tiers.fill(row);
          report(result, save, "Saved. New sessions use these models.");
          await update(row);
        } catch (failure) {
          report(result, save, failure.message, true);
        } finally {
          setBusy(save, false);
        }
      })();
    });
    const tierSection = section("Tier models",
      el("p", "connections-hint small muted", "The model each tier uses in Claude sessions."), tiers.grid);
    tierSection.append(actions);
    card.append(tierSection);
  }

  function keyPanel(provider, card, result) {
    const source = isSource(provider);
    const url = textInput("url", provider.url ?? "", "url");
    url.placeholder = "https://";
    url.required = true;
    const key = textInput("key", "", "password");
    const windowInput = textInput("window", provider.window ?? "");
    windowInput.inputMode = "numeric";
    const tiers = !source && provider.tiers ? tierGrid(provider) : null;
    const models = note("connections-hint small muted");
    const save = actionButton(source ? "Save changes" : "Save", "primary", "submit", "check");
    const remove = actionButton("Remove key", "secondary error", "button", "trash");
    const actions = el("div", "connections-toolbar");
    const check = group();
    actions.append(group(save), check);
    const test = testControls(provider, check, result);
    let refresh = null;
    if (tiers && PICKERS.includes(provider.id)) {
      check.append(refresh = refreshButton(provider, result, (data) => { tiers.suggest(data); tiers.recommend(data.updates); standing(card, result, data.checked === false ? NO_CATALOG[provider.id] : ""); }));
    }
    check.append(remove);

    const dirtyNote = el("p", "");
    let saving = false;
    // Sources keep Save visible; catalog pickers reveal it after changes.
    let saved = {url: "", window: ""};
    const syncSave = () => {
      if (!source && !(tiers && PICKERS.includes(provider.id))) return;
      const dirty = Boolean(tiers?.dirty() || key.value !== "" || url.value !== saved.url || windowInput.value !== saved.window);
      if (source) {
        save.disabled = saving || !dirty;
        dirtyNote.textContent = dirty ? "Unsaved changes" : "No unsaved changes";
      } else save.hidden = !dirty;
    };
    for (const input of [url, key, windowInput]) input.addEventListener("input", syncSave);
    tiers?.watch(syncSave);
    const sync = (row) => {
      key.placeholder = row.has_key ? "Saved — type to replace" : "";
      remove.hidden = !row.has_key;
      url.value = row.url ?? "";
      windowInput.value = row.window ?? "";
      saved = {url: url.value, window: windowInput.value};
      tiers?.fill(row);
      syncSave();
    };
    const loadModels = async (row) => {
      if (!tiers) return;
      if (PICKERS.includes(provider.id)) {
        setBusy(refresh, true);
        try {
          const data = await api.modelUpdates(provider.id);
          tiers.suggest(data);
          tiers.recommend(data.updates);
          standing(card, result, data.checked === false ? NO_CATALOG[provider.id] : "");
        } catch (failure) {
          say(models, failure.message);
        } finally {
          setBusy(refresh, false);
        }
        return;
      }
      if (!row.has_key) return;
      say(models, "Reading the model list…");
      try {
        const {models: ids} = await api.listModels(provider.id);
        tiers.suggest(ids);
        say(models, ids.length ? ids.length + " models to choose from: start typing in a tier field." : "");
      } catch (failure) {
        say(models, failure.message + " Type the model ids yourself.");
      }
    };
    const run = async (button, action, done) => {
      if (source) {
        saving = true;
        syncSave();
        remove.disabled = url.disabled = key.disabled = windowInput.disabled = true;
      }
      setBusy(button, true);
      say(result, "");
      try {
        const row = await action();
        key.value = "";
        sync(row);
        report(result, button, done);
        await update(row);
        await loadModels(row);
      } catch (failure) {
        report(result, button, failure.message, true);
      } finally {
        setBusy(button, false);
        if (source) {
          saving = false;
          remove.disabled = url.disabled = key.disabled = windowInput.disabled = false;
          syncSave();
        }
      }
    };

    card.addEventListener("submit", (event) => {
      event.preventDefault();
      if (save.disabled || save.hidden) return;
      if (!url.checkValidity()) {
        report(result, save, "Enter a URL, for example https://api.example.com/endpoint.", true);
        url.focus();
        return;
      }
      const body = {url: url.value.trim(), ...(tiers?.values() ?? {})};
      if (key.value) body.key = key.value; // an empty field is never sent, so the saved key stays until replaced
      if ((tiers || (source && provider.window != null)) && windowInput.value.trim()) body.window = Number(windowInput.value.trim());
      run(save, () => api.saveConnection(provider.id, body), source ? "Source saved." : "Saved. New sessions use it.");
    });
    remove.addEventListener("click", () => {
      if (remove.disabled) return;
      askConfirm({
        title: `Remove the ${provider.name} key?`,
        text: (source ? "FreeModels will no longer use this source. " : "") +
          (provider.tiers ? "The URL, tier models and window go back to the defaults." : "The URL goes back to the default."),
        label: "Remove key",
        run: () => run(remove, async () => {
          await api.deleteConnection(provider.id);
          return (await api.listConnections()).providers.find(({id}) => id === provider.id);
        }, "Key removed."),
      });
    });

    const connectionFields = el("div", "connections-fields");
    const keyField = field("API key", key, source ? "Leave blank to keep the saved key at the same URL." : "Stored on this PC and never shown again.");
    connectionFields.append(field("URL", url, source ? "Router address. Plain HTTP sends the key unencrypted." : "Base URL requests are sent to."));
    if (source) {
      if (provider.window != null) connectionFields.append(field("Context window", windowInput, "In tokens. Leave blank to keep the default."));
      connectionFields.append(keyField);
      const sourceActions = el("div", "source-actions");
      for (const [button, label] of [[test, "Test connection"], [save, "Save changes"], [remove, "Remove key"]]) {
        const content = el("span", "source-action-content");
        content.append(button.firstElementChild, document.createTextNode(label));
        button.prepend(content);
        button.classList.remove("icon-button");
        sourceActions.append(button);
      }
      const statusLine = el("div", "source-status");
      statusLine.append(dirtyNote);
      const info = el("div", "source-security");
      info.append(el("strong", "", "Connection check"), el("p", "", "Tests read the saved model catalog without sending a generation request. Qualify discovered routes in Benchmarks."));
      card.append(el("p", "source-help", "Manage this source's endpoint, context window and credentials."), connectionFields, statusLine, sourceActions, info);
    } else {
      // Without tier models the provider runs Claude's own models, whose windows Claude Code knows.
      const windowed = tiers && (provider.window != null || provider.id === "anthropic");
      if (windowed) connectionFields.append(field("Context window", windowInput, "In tokens. Leave blank to keep the default."));
      if (PICKERS.includes(provider.id)) { connectionFields.classList.add("pair"); keyField.classList.add("wide"); }
      connectionFields.append(keyField);
      const connection = section("Connection", connectionFields);
      connection.append(actions);
      card.append(connection);
      card.dataset.info = "Requests go directly from Claude Code to this endpoint. The key is stored on this PC and never shown again.";
      if (tiers) {
        const use = provider.id === "openai" ? "bridge" : "Claude";
        const tierSection = section("Tier models", el("p", "connections-hint small muted", `The model each tier uses in ${use} sessions.`), models, tiers.grid);
        tierSection.classList.add("no-rule");
        card.append(tierSection);
      }
    }
    sync(provider);
    loadModels(provider);
  }

  // One icon button in the footer; its text shows only while pressed, and only for providers that have one.
  function infoPopover() {
    const wrap = el("span", "connections-info");
    const button = el("button", "icon-button");
    button.type = "button";
    button.setAttribute("popovertarget", "connections-info-pop");
    button.title = button.ariaLabel = "About this connection";
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
    svg.setAttribute("class", "icon");
    svg.setAttribute("aria-hidden", "true");
    use.setAttribute("href", "#i-info");
    svg.append(use);
    button.append(svg);
    const pop = el("div", "connections-info-pop small");
    pop.id = "connections-info-pop";
    pop.setAttribute("popover", "");
    wrap.append(button, pop);
    wrap.hidden = true;
    return {node: wrap, set(text) {
      pop.hidePopover();
      pop.textContent = text ?? "";
      wrap.hidden = !text;
    }};
  }

  function buildPanel(provider) {
    const card = el("form", "connections-card");
    card.noValidate = true;
    const badge = el("span", "connections-badge small");
    // The modal title names the provider; only a FreeModels source needs its own heading.
    card.badge = badge;
    const sync = (row) => {
      badge.textContent = statusText(row);
      badge.toggleAttribute("data-ready", Boolean(row.ready));
    };
    sync(provider);
    const result = message;
    const build = {codex: codexPanel, claude: claudePanel}[provider.kind] ?? keyPanel;
    if (isSource(provider)) {
      const head = el("div", "connections-card-head");
      head.append(el("h4", "", provider.name), badge);
      card.append(head);
    }
    build(provider, card, result);
    return {card, sync};
  }

  let opening = 0;
  async function show() {
    const version = ++opening;
    say(error, "");
    say(loading, providers.length ? "" : "Loading…");
    try {
      const answer = await api.listConnections();
      if (version !== opening) return;
      providers = answer.providers;
      panels.clear();
      sources.replaceChildren();
      sourceView = undefined;
      render();
    } catch (failure) {
      if (version === opening) say(error, failure.message);
    } finally {
      if (version === opening) say(loading, "");
    }
  }

  window.addEventListener("hashchange", () => { if (root.open) render(); });

  return {show};
}
