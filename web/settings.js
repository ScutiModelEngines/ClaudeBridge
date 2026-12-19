import {setButtonBusy} from "./dom.mjs";

export const modeLabels = {
  default: "Ask before changes", acceptEdits: "Accept edits", plan: "Plan mode",
  bypassPermissions: "Bypass permissions"
};
export const effortOptions = ["low", "medium", "high", "xhigh", "max"];
export const titleCase = (text) => text ? text[0].toUpperCase() + text.slice(1) : "";

export function providerLabel(id, providers) {
  return providers.find((provider) => provider.id === id)?.label ?? id;
}

// Provider order with a gap between groups; a provider not listed goes last.
const providerGroups = [["freemodels"], ["claude", "codex"], ["anthropic", "openai"], ["minimax", "deepseek"]];
export const providerGroup = (id) => {
  const group = providerGroups.findIndex((ids) => ids.includes(id));
  return group < 0 ? providerGroups.length : group;
};
const providerRank = (id) => {
  const rank = providerGroups.flat().indexOf(id);
  return rank < 0 ? providerGroups.flat().length : rank;
};

const TIER_MARKS = {haiku: "light", sonnet: "standard", opus: "heavy", fable: "extreme"};
// Mark name of a model tier (the i-t-<tier> symbols); a model that is no tier gets the plain plug.
export const tierMark = (model) => {
  const tier = TIER_MARKS[model] ?? String(model).replace(/^freemodels-/, "");
  return document.getElementById("i-t-" + tier) ? "t-" + tier : "plug";
};
export const effortMark = (value) => String(effortOptions.indexOf(value) + 1);

// A mark is an icon name, or one digit for the effort number.
function markNode(mark) {
  if (/^\d$/.test(mark)) {
    const number = document.createElement("span");
    number.className = "mark";
    number.textContent = mark;
    return number;
  }
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const use = document.createElementNS(ns, "use");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  use.setAttribute("href", "#i-" + (document.getElementById("i-" + mark) ? mark : "plug"));
  svg.append(use);
  return svg;
}

// Before the list opens, work out which side it opens to, so its items slide from the select and the nearest one moves first.
function placeItems(select) {
  const items = [...select.querySelectorAll("option")];
  const box = select.getBoundingClientRect();
  const below = innerHeight - box.bottom;
  const need = items.length * 34 + select.querySelectorAll("hr").length * 8 + 16;
  const above = below < need && box.top > below;
  select.dataset.side = above ? "above" : "below";
  select.style.setProperty("--from", above ? "10px" : "-10px");
  select.style.setProperty("--count", items.length);
  items.forEach((item, index) => item.style.setProperty("--rank", above ? items.length - 1 - index : index));
}

// options: [value, label, mark?]; null is a gap. Only a select with data-rich (customizable select) shows marks and gaps.
export function fillSelect(select, options, selected) {
  const rich = "rich" in select.dataset;
  const nodes = options.filter((entry) => rich || entry).map((entry) => {
    if (!entry) return document.createElement("hr");
    const [value, label, mark] = entry;
    const option = document.createElement("option");
    option.value = value;
    if (rich && mark) option.append(markNode(mark), Object.assign(document.createElement("span"), {textContent: label}));
    else option.textContent = label;
    return option;
  });
  if (rich) {
    const button = document.createElement("button");
    button.append(document.createElement("selectedcontent"));
    nodes.unshift(button);
  }
  select.replaceChildren(...nodes);
  if (rich && !select.dataset.sided) {
    select.dataset.sided = "";
    for (const type of ["pointerdown", "keydown"]) select.addEventListener(type, () => placeItems(select), true);
  }
  if (options.some((entry) => entry?.[0] === selected)) select.value = selected;
}

export function selectableProviders(providers) {
  return providers.filter(({selectable}) => selectable !== false).sort((a, b) => providerRank(a.id) - providerRank(b.id));
}

export function fillProviders(select, providers, selected) {
  const rows = selectableProviders(providers);
  fillSelect(select, rows.flatMap(({id, label}, index) => [
    ...(index && providerGroup(id) !== providerGroup(rows[index - 1].id) ? [null] : []), [id, label ?? id, "p-" + id]
  ]), selected);
}

// "sonnet" is a tier: each provider maps it to its own model, so the label names both.
export function modelLabel(providers, provider, model) {
  return providers.find(({id}) => id === provider)?.model_labels?.[model] ?? model;
}

export function fillModels(select, providers, provider, selected) {
  const models = providers.find(({id}) => id === provider)?.models ?? [];
  // Standard unless told otherwise: the first tier in the list is Light.
  selected ??= models.includes("sonnet") ? "sonnet" : undefined;
  const options = [...new Set(selected ? [...models, selected] : models)];
  fillSelect(select, options.map((model) => [model, modelLabel(providers, provider, model), tierMark(model)]), selected);
}

// The browser cannot read a folder path, so the bridge opens the Windows folder dialog.
export function bindBrowse(button, input, api) {
  button.addEventListener("click", async () => {
    button.disabled = true;
    button.dataset.busy = "";
    const spinner = button.appendChild(document.createElement("span"));
    spinner.className = "spinner";
    try {
      const {path} = await api.pickFolder(input.value);
      if (path) {
        input.value = path;
        input.dispatchEvent(new Event("input"));
      }
    } catch (failure) {
      input.setCustomValidity(failure.message);
      input.reportValidity();
      input.setCustomValidity("");
    } finally {
      spinner.remove();
      delete button.dataset.busy;
      button.disabled = false;
    }
  });
}

export function initSettings({store, api, dialog}) {
  const form = dialog.querySelector("form");
  const fields = form.elements;
  const save = form.querySelector('button[type="submit"]');
  const error = dialog.querySelector("#settings-error");
  const warning = dialog.querySelector("#settings-warning");
  let opening = 0;
  let saving;

  function syncWarning() {
    warning.hidden = fields.default_permission_mode.value !== "bypassPermissions";
  }

  function setBusy(busy) {
    setButtonBusy(save, busy, busy || !fields.default_model.value);
  }

  function showError(failure) {
    error.textContent = failure.message;
    error.hidden = false;
  }

  bindBrowse(form.querySelector("[data-browse]"), fields.default_cwd, api);
  fields.default_provider.addEventListener("change", () => {
    fillModels(fields.default_model, store.state.providers, fields.default_provider.value);
    setBusy(Boolean(saving));
  });
  fields.default_permission_mode.addEventListener("change", syncWarning);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (save.disabled) return;
    const version = opening;
    const values = Object.fromEntries(new FormData(form));
    values.default_cwd = values.default_cwd.trim();
    error.hidden = true;
    setBusy(true);
    try {
      saving = api.putSettings(values);
      await saving;
      if (dialog.open && version === opening) dialog.close();
    } catch (failure) {
      if (dialog.open && version === opening) showError(failure);
    } finally {
      saving = undefined;
      if (dialog.open && version === opening) {
        setBusy(false);
        save.focus();
      }
    }
  });

  return {
    async open() {
      if (dialog.open) return;
      const version = ++opening;
      for (const select of form.querySelectorAll("select")) select.replaceChildren();
      fields.default_cwd.value = "";
      fields.default_cwd.readOnly = true;
      error.hidden = true;
      syncWarning();
      setBusy(true);
      dialog.showModal();
      try {
        await saving?.catch(() => {});
        const [defaults, providers] = await Promise.all([api.getSettings(), store.actions.loadProviders()]);
        if (!dialog.open || version !== opening) return;
        fillProviders(fields.default_provider, providers, defaults.default_provider);
        const model = fields.default_provider.value === defaults.default_provider ? defaults.default_model : undefined;
        fillModels(fields.default_model, providers, fields.default_provider.value, model);
        fillSelect(fields.default_effort, effortOptions.map((value) => [value, titleCase(value)]), defaults.default_effort);
        fillSelect(fields.default_permission_mode, Object.entries(modeLabels), defaults.default_permission_mode);
        fields.default_cwd.value = defaults.default_cwd ?? "";
        fields.default_cwd.readOnly = false;
        syncWarning();
      } catch (failure) {
        if (dialog.open && version === opening) showError(failure);
      } finally {
        if (dialog.open && version === opening) setBusy(false);
      }
    }
  };
}
