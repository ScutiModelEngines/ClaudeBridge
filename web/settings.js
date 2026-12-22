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
const providerGroups = [["freemodels"], ["claude", "codex"], ["anthropic", "openai"], ["deepseek", "minimax"], ["omniroute", "freellmapi"]];
export const providerGroup = (id) => {
  const group = providerGroups.findIndex((ids) => ids.includes(id));
  return group < 0 ? providerGroups.length : group;
};
export const providerRank = (id) => {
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

// options: [value, label, mark?]; null is a gap. A select with data-rich keeps marks and gaps in its options; the start panel shows them as the footer's dropdown.
export function fillSelect(select, options, selected) {
  const rich = "rich" in select.dataset;
  const nodes = options.filter((entry) => rich || entry).map((entry) => {
    if (!entry) return document.createElement("hr");
    const [value, label, mark, disabled] = entry;
    const option = document.createElement("option");
    option.value = value;
    option.disabled = Boolean(disabled);
    if (rich && mark) option.append(markNode(mark), Object.assign(document.createElement("span"), {textContent: label}));
    else option.textContent = label;
    return option;
  });
  select.replaceChildren(...nodes);
  if (options.some((entry) => entry?.[0] === selected)) select.value = selected;
}

export function selectableProviders(providers) {
  return providers.filter(({selectable}) => selectable !== false).sort((a, b) => providerRank(a.id) - providerRank(b.id));
}

export function fillProviders(select, providers, selected) {
  const rows = selectableProviders(providers);
  // A provider that is not set up or not reachable stays listed but cannot be picked.
  fillSelect(select, rows.flatMap(({id, label, usable}, index) => [
    ...(index && providerGroup(id) !== providerGroup(rows[index - 1].id) ? [null] : []),
    [id, (label ?? id) + (usable === false ? " (Unavailable)" : ""), "p-" + id, usable === false && id !== selected]
  ]), selected);
}

// "sonnet" is a tier: each provider maps it to its own model, so the label names both.
export function modelLabel(providers, provider, model) {
  return providers.find(({id}) => id === provider)?.model_labels?.[model] ?? model;
}

// FreeRouter lists its tiers, then the pinned named models, then the unpinned ones, each with the available first (FreeRouter orders them); the number is the group (a gap goes between groups).
export const modelGroup = (row, model) => row?.id === "freemodels" ? row.model_groups?.[model] ?? 0 : 0;
export const groupModels = (row, models) => row?.id === "freemodels"
  ? [...models].sort((a, b) => modelGroup(row, a) - modelGroup(row, b)) : models;

export function fillModels(select, providers, provider, selected) {
  const row = providers.find(({id}) => id === provider);
  const models = groupModels(row, row?.models ?? []);
  // Standard unless told otherwise: the first tier in the list is Light.
  selected ??= models.includes("sonnet") ? "sonnet" : undefined;
  const options = [...new Set(selected ? [...models, selected] : models)];
  fillSelect(select, options.flatMap((model, index) => [
    ...(index && modelGroup(row, model) !== modelGroup(row, options[index - 1]) ? [null] : []),
    [model, modelLabel(providers, provider, model), tierMark(model)]
  ]), selected);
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
        fillSelect(fields.default_effort, effortOptions.map((value) => [value, titleCase(value), effortMark(value)]), defaults.default_effort);
        fillSelect(fields.default_permission_mode, Object.entries(modeLabels).map(([value, label]) => [value, label, "m-" + value]), defaults.default_permission_mode);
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
