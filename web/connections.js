// The Connections modal (#providers, #providers/<id>): one place to set up each provider.
import {element as el, highlighter, pageHead, setButtonBusy as setBusy} from "./dom.mjs";
import {initFreeModels} from "./freemodels.js";
import {providerGroup, providerRank} from "./settings.js";

const TIER_FIELDS = [["haiku", "Light"], ["sonnet", "Standard"], ["opus", "Heavy"], ["fable", "Extreme"]];
const LOGIN_POLL_MS = 2000;
const PICKERS = ["openai", "anthropic"]; // API providers whose tier models are picked from their catalog

function actionButton(label, className, type = "button") {
  const button = el("button", "connections-button " + className);
  button.type = type;
  const spinner = el("span", "spinner");
  spinner.hidden = true;
  button.append(el("span", "", label), spinner);
  return button;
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
    try { localStorage.setItem("connections-collapsed", collapsed ? "1" : "0"); } catch {}
  });
  // Footer row of the modal: collapse control on the left, connection info on the right.
  const footer = el("div", "connections-footer");
  const info = infoPopover();
  const status = el("span", "connections-status");
  const end = el("div", "connections-footer-end");
  end.append(info.node, status);
  footer.append(toggle, end);
  side.append(nav);
  layout.append(side, detail, footer);
  let saved = "1"; // collapsed until the user chooses otherwise
  try { saved = localStorage.getItem("connections-collapsed") ?? saved; } catch {}
  setCollapsed(saved !== "0");
  root.replaceChildren(head, error, loading, layout);

  let providers = [];
  let freeModels = null;
  const panels = new Map(); // one built form per provider, so typing survives a look at another one
  const sources = el("div", "freemodels-source-body");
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
    const picked = providers.find(({id}) => id === selectedId());
    const sourceLink = picked != null && isSource(picked);
    if (!picked || isFreeModels(selectedId()) || sourceLink) {
      renderList(FREEMODELS);
      freeModels ??= initFreeModels({api, refreshProviders, sources});
      if (!sources.childElementCount) sources.append(...providers.filter(isSource).map(panelFor));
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
      freeModels?.sourceChanged(row.id);
      renderList(nav.querySelector("[aria-current]")?.dataset.id);
      return;
    }
    renderList(nav.querySelector("[aria-current]")?.dataset.id);
    await refreshProviders?.();
  }

  function testControls(provider, actions, result) {
    const test = actionButton("Test connection", "secondary");
    const source = isSource(provider);
    test.title = source ? "Checks the saved model list without sending a generation request."
      : "Sends one short request; it costs a few tokens.";
    test.addEventListener("click", async () => {
      setBusy(test, true);
      say(result, "Testing…");
      result.classList.remove("error");
      try {
        if (source) {
          const {models} = await api.listModels(provider.id);
          say(result, `Connected. ${models.length} model IDs listed.`);
        } else {
          const answer = await api.testRoute(provider.id, "sonnet");
          result.classList.toggle("error", !answer.ok);
          say(result, answer.message);
        }
      } catch (failure) {
        result.classList.add("error");
        say(result, failure.message);
      } finally {
        setBusy(test, false);
      }
    });
    actions.append(test);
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
    let catalog = {models: [], deprecated: [], recommended: {}};
    // A select lists the current models, then the deprecated ones apart. The model it holds is always listed.
    const fillOptions = () => {
      const all = [...catalog.models, ...(catalog.deprecated ?? [])];
      if (!pick) return list.replaceChildren(...all.map((model) => new Option(model)));
      for (const [id] of TIER_FIELDS) {
        const current = inputs[id].value;
        const option = (model) => new Option(catalog.recommended?.[id] === model ? model + " (recommended)" : model, model);
        const older = new Set(catalog.deprecated ?? []);
        const now = [...new Set([...(current && !older.has(current) ? [current] : []), ...catalog.models])];
        // A blank separator sets the deprecated models apart. Not an optgroup (the menu merges its items on hover), and not a styled disabled option (the select then stops repainting its chosen value).
        const gap = el("hr");
        gap.className = "connections-option-gap";
        inputs[id].replaceChildren(...now.map(option), ...(older.size ? [gap, ...[...older].map(option)] : []));
        inputs[id].value = current;
      }
    };
    const suggest = (models) => { catalog = Array.isArray(models) ? {models} : models; fillOptions(); };
    const values = () => Object.fromEntries(TIER_FIELDS
      .map(([id]) => [id, inputs[id].value.trim()]).filter(([, value]) => value));
    const fill = (row) => {
      for (const [id] of TIER_FIELDS) {
        if (pick && row[id] && ![...inputs[id].options].some((option) => option.value === row[id])) {
          inputs[id].prepend(new Option(row[id]));
        }
        inputs[id].value = row[id] ?? "";
      }
      refresh();
    };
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
    for (const [id] of TIER_FIELDS) inputs[id].addEventListener(pick ? "change" : "input", refresh);
    const recommend = (updates) => { newer = updates ?? {}; refresh(); };
    return {grid, suggest, values, fill, recommend};
  }

  function codexPanel(provider, card, result) {
    const signIn = actionButton(provider.ready ? "Sign in again" : "Sign in with ChatGPT",
      provider.ready ? "secondary" : "primary");
    const tiers = tierGrid(provider);
    tiers.suggest(provider);
    api.modelUpdates(provider.id).then((data) => { tiers.suggest(data.models?.length ? data : provider); tiers.recommend(data.updates); }, () => {});
    const save = actionButton("Save models", provider.ready ? "primary" : "secondary", "submit");
    const actions = el("div", "connections-actions row");
    actions.append(signIn, save);
    testControls(provider, actions, result);

    // The sign-in happens in the browser tab Codex opens: ask until the bridge has the login, or Codex has ended.
    async function waitForLogin() {
      setBusy(signIn, true);
      say(result, "Finish the sign-in in the browser tab that opened.");
      result.classList.remove("error");
      let row = null;
      while (card.isConnected || !row) {
        await new Promise((resolve) => setTimeout(resolve, LOGIN_POLL_MS));
        row = (await api.listConnections()).providers.find(({id}) => id === "codex");
        if (!row.signing_in) break;
      }
      setBusy(signIn, false);
      say(result, row?.ready ? "Signed in." : "Sign-in did not finish.");
      result.classList.toggle("error", !row?.ready);
      if (row) await update(row);
    }

    const fail = (failure) => {
      setBusy(signIn, false);
      result.classList.add("error");
      say(result, failure.message);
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
      if (save.disabled) return;
      setBusy(save, true);
      (async () => {
        try {
          const row = await api.saveConnection("codex", tiers.values());
          tiers.fill(row);
          result.classList.remove("error");
          say(result, "Saved. New sessions use these models.");
          await update(row);
        } catch (failure) {
          result.classList.add("error");
          say(result, failure.message);
        } finally {
          setBusy(save, false);
        }
      })();
    });
    card.append(section("Tier models",
      el("p", "connections-hint small muted", "The model each tier uses in bridge sessions."), tiers.grid), result, actions);
    if (provider.signing_in) waitForLogin().catch(fail);
  }

  function claudePanel(provider, card, result) {
    card.dataset.info = "Claude Code uses its own sign-in. To sign in or change the account, run claude in a terminal and type /login.";
    const signIn = actionButton("Sign in again", "secondary");
    signIn.title = "Opens a terminal tab that runs claude /login.";
    const tiers = tierGrid(provider);
    tiers.suggest(provider);
    api.modelUpdates(provider.id).then((data) => { tiers.suggest(data.models?.length ? data : provider); tiers.recommend(data.updates); }, () => {});
    const save = actionButton("Save models", "primary", "submit");
    const actions = el("div", "connections-actions row");
    actions.append(signIn, save);
    testControls(provider, actions, result);
    signIn.addEventListener("click", async () => {
      setBusy(signIn, true);
      result.classList.remove("error");
      try {
        await api.claudeLogin();
        say(result, "Finish the sign-in in the terminal tab that opened.");
      } catch (failure) {
        result.classList.add("error");
        say(result, failure.message);
      } finally {
        setBusy(signIn, false);
      }
    });
    card.addEventListener("submit", (event) => {
      event.preventDefault();
      if (save.disabled) return;
      setBusy(save, true);
      (async () => {
        try {
          const row = await api.saveConnection("claude", tiers.values());
          tiers.fill(row);
          result.classList.remove("error");
          say(result, "Saved. New sessions use these models.");
          await update(row);
        } catch (failure) {
          result.classList.add("error");
          say(result, failure.message);
        } finally {
          setBusy(save, false);
        }
      })();
    });
    card.append(section("Tier models",
      el("p", "connections-hint small muted", "The model each tier uses in Claude sessions."), tiers.grid), result, actions);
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
    const save = actionButton("Save", "primary", "submit");
    const remove = actionButton("Remove key", "secondary error connections-remove");
    const actions = el("div", "connections-actions row");
    actions.append(save);
    testControls(provider, actions, result);
    actions.append(remove);

    const sync = (row) => {
      key.placeholder = row.has_key ? "Saved — type to replace" : "";
      remove.hidden = !row.has_key;
      url.value = row.url ?? "";
      windowInput.value = row.window ?? "";
      tiers?.fill(row);
    };
    const loadModels = async (row) => {
      if (!tiers || !row.has_key) return;
      say(models, "Reading the model list…");
      try {
        if (PICKERS.includes(provider.id)) {
          const data = await api.modelUpdates(provider.id);
          tiers.suggest(data);
          tiers.recommend(data.updates);
          say(models, "");
          return;
        }
        const {models: ids} = await api.listModels(provider.id);
        tiers.suggest(ids);
        say(models, ids.length ? ids.length + " models to choose from: start typing in a tier field." : "");
      } catch (failure) {
        say(models, failure.message + " Type the model ids yourself.");
      }
    };
    const run = async (button, action, done) => {
      setBusy(button, true);
      say(result, "");
      try {
        const row = await action();
        key.value = "";
        sync(row);
        result.classList.remove("error");
        say(result, done);
        await update(row);
        await loadModels(row);
      } catch (failure) {
        result.classList.add("error");
        say(result, failure.message);
      } finally {
        setBusy(button, false);
      }
    };

    card.addEventListener("submit", (event) => {
      event.preventDefault();
      if (save.disabled) return;
      if (!url.checkValidity()) {
        result.classList.add("error");
        say(result, "Enter a URL, for example https://api.example.com/endpoint.");
        url.focus();
        return;
      }
      const body = {url: url.value.trim(), ...(tiers?.values() ?? {})};
      if (key.value) body.key = key.value; // an empty field is never sent, so the saved key stays until replaced
      if (tiers && windowInput.value.trim()) body.window = Number(windowInput.value.trim());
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
    connectionFields.append(
      field("URL", url, source ? "Router address. Plain HTTP sends the key unencrypted." : "Base URL requests are sent to."),
      field("API key", key, source ? "Leave blank to keep the saved key at the same URL." : "Stored on this PC and never shown again."));
    if (source) {
      card.append(connectionFields);
    } else {
      // Without tier models the provider runs Claude's own models, whose windows Claude Code knows.
      if (tiers && provider.window != null) connectionFields.append(field("Context window", windowInput, "In tokens. Leave blank to keep the default."));
      card.append(section("Connection", connectionFields));
      card.dataset.info = "Requests go directly from Claude Code to this endpoint. The key is stored on this PC and never shown again.";
      if (tiers) card.append(section("Tier models", models, tiers.grid));
    }
    card.append(result, actions);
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
    const result = note("small result-note");
    result.role = "status";
    const build = {codex: codexPanel, claude: claudePanel}[provider.kind] ?? keyPanel;
    if (isSource(provider)) {
      const head = el("div", "connections-card-head");
      head.append(el("h4", "", provider.name));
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
