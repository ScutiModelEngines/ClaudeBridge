const TIER_FIELDS = [
  ["haiku", "Light"], ["sonnet", "Standard"], ["opus", "Heavy"], ["fable", "Extreme"]
];

function el(tag, className = "", text = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

// The button keeps its size while it saves: the spinner takes the icon's place, the label only turns invisible.
function setBusy(button, busy) {
  button.disabled = busy;
  button.setAttribute("aria-busy", String(busy));
  button.querySelector("span").style.visibility = busy ? "hidden" : "";
  button.querySelector(".spinner").hidden = !busy;
}

function actionButton(label, className) {
  const button = el("button", className);
  button.type = "button";
  button.append(el("span", "", label), el("span", "spinner"));
  return button;
}

export function initKeys({api, root, refreshProviders, askConfirm}) {
  const head = el("div", "keys-head row spread");
  const back = el("a", "keys-back", "Back");
  back.href = "#";
  // A plain "#" link would resolve against the page's <base> and reload it.
  back.addEventListener("click", (event) => {
    event.preventDefault();
    location.hash = "";
  });
  head.append(el("h2", "", "API keys"), back);
  const error = el("p", "keys-error small error result-note");
  error.role = "alert";
  const status = el("p", "small muted");
  status.role = "status";
  const list = el("div", "keys-list");
  root.replaceChildren(head, el("p", "keys-note small muted", "One upstream API endpoint per provider. Changes apply to new requests."),
    error, status, list);

  const fail = (message) => {
    error.textContent = message;
    error.hidden = !message;
  };

  function buildForm(provider) {
    const card = el("form", "keys-row");
    card.noValidate = true;
    const name = el("div", "row spread");
    const title = el("strong", "keys-name", provider.name);
    const saved = el("span", "keys-saved small muted", provider.has_key ? "Key saved" : "No key");
    name.append(title, saved);
    const fields = el("div", "keys-fields");
    const row = (labelText, input) => {
      const label = el("label", "keys-field");
      label.append(el("span", "keys-label", labelText), input);
      return label;
    };
    const url = el("input");
    url.type = "url";
    url.name = "url";
    url.value = provider.url ?? "";
    url.placeholder = "https://";
    url.autocomplete = "url";
    url.spellcheck = false;
    url.required = true;
    const key = el("input");
    key.type = "password";
    key.name = "key";
    key.value = "";
    key.placeholder = provider.has_key ? "Saved — type to replace" : "";
    key.autocomplete = "off";
    key.spellcheck = false;
    const keyNote = el("span", "keys-label small muted", provider.has_key ? "A key is saved for this provider." : "");
    const windowInput = el("input");
    windowInput.type = "text";
    windowInput.name = "window";
    windowInput.value = provider.window ?? "";
    windowInput.inputMode = "numeric";
    windowInput.autocomplete = "off";
    windowInput.spellcheck = false;
    windowInput.placeholder = "e.g. 200000";
    const tierInputs = {};
    const tierGrid = el("div", "keys-tiers");
    for (const [id, label] of TIER_FIELDS) {
      const input = el("input");
      input.type = "text";
      input.name = id;
      input.value = provider[id] ?? "";
      input.autocomplete = "off";
      input.spellcheck = false;
      tierInputs[id] = input;
      tierGrid.append(row(label, input));
    }
    fields.append(row("URL", url), row("API key", key), keyNote,
      el("div", "keys-window", row("Context window", windowInput)), tierGrid);

    const formError = el("p", "small error result-note");
    formError.id = "keys-error-" + provider.id;
    formError.role = "alert";
    url.setAttribute("aria-describedby", formError.id);
    const showFormError = (message) => {
      formError.textContent = message ?? "";
      formError.hidden = !message;
    };

    const save = el("button", "primary");
    save.type = "submit";
    save.append(el("span", "", "Save"), el("span", "spinner"));
    const remove = actionButton("Remove key", "secondary keys-remove");
    remove.hidden = !provider.has_key;
    const actions = el("div", "keys-actions row");
    actions.append(save, remove);

    const syncSaved = (hasKey) => {
      saved.textContent = hasKey ? "Key saved" : "No key";
      keyNote.textContent = hasKey ? "A key is saved for this provider." : "";
      key.placeholder = hasKey ? "Saved — type to replace" : "";
      remove.hidden = !hasKey;
    };

    remove.addEventListener("click", () => {
      if (remove.disabled) return;
      askConfirm({
        title: "Remove the key?",
        text: provider.name + " loses its saved API key. The URL and tier models stay.",
        label: "Remove key",
        run: async () => {
          setBusy(remove, true);
          showFormError("");
          try {
            const row = await api.deleteKey(provider.id);
            key.value = "";
            syncSaved(Boolean(row?.has_key));
            await refreshProviders?.();
          } catch (failure) {
            showFormError(failure.message);
          } finally {
            setBusy(remove, false);
          }
        }
      });
    });

    card.addEventListener("submit", (event) => {
      event.preventDefault();
      if (save.disabled) return;
      if (!url.checkValidity()) {
        showFormError("Enter a URL, for example https://api.example.com/endpoint.");
        url.focus();
        return;
      }
      const body = {url: url.value.trim()};
      if (key.value) body.key = key.value; // an empty field is never sent, so the saved key stays until replaced
      for (const [id] of TIER_FIELDS) {
        const value = tierInputs[id].value.trim();
        if (value) body[id] = value;
      }
      const windowValue = windowInput.value.trim();
      if (windowValue) body.window = Number(windowValue);  // the API takes a number
      setBusy(save, true);
      showFormError("");
      (async () => {
        try {
          const row = await api.putKey(provider.id, body);
          key.value = "";
          syncSaved(Boolean(row?.has_key));
          url.value = row?.url ?? url.value;
          windowInput.value = row?.window ?? "";
          for (const [id] of TIER_FIELDS) tierInputs[id].value = row?.[id] ?? "";
          await refreshProviders?.();
        } catch (failure) {
          showFormError(failure.message);
        } finally {
          setBusy(save, false);
        }
      })();
    });

    card.append(name, fields, formError, actions);
    return card;
  }

  let opening = 0;
  async function show() {
    const version = ++opening;
    fail("");
    status.textContent = "Loading…";
    list.replaceChildren();
    try {
      const {providers} = await api.listKeys();
      if (version === opening) list.replaceChildren(...providers.map(buildForm));
    } catch (failure) {
      if (version === opening) fail(failure.message);
    }
  }

  return {show};
}
