const PROVIDER_NAMES = {freellmapi: "FreeLLMAPI", omniroute: "OmniRoute"};

function el(tag, className = "", text = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

export function initMcp({api, root}) {
  const head = el("div", "mcp-head row spread");
  const back = el("a", "mcp-back", "Back");
  back.href = "#";
  // A plain "#" link would resolve against the page's <base> and reload it.
  back.addEventListener("click", (event) => {
    event.preventDefault();
    location.hash = "";
  });
  head.append(el("h2", "", "MCP servers"), back);
  const error = el("p", "mcp-error small error result-note");
  error.role = "alert";
  const status = el("p", "small muted");
  status.role = "status";
  const list = el("ul", "mcp-list");
  root.replaceChildren(head, el("p", "mcp-note small muted", "Changes apply to new sessions."), error, status, list);

  const fail = (message) => {
    error.textContent = message;
    error.hidden = !message;
  };

  function buildRow(server) {
    const row = el("li", "mcp-row row spread");
    const info = el("div", "mcp-info");
    const problem = el("p", "mcp-problem small error");
    const showProblem = (text) => {
      problem.textContent = text ?? "";
      problem.hidden = !text;
    };
    showProblem(server.problem);
    const providers = server.providers.map((id) => PROVIDER_NAMES[id] ?? id).join(" and ");
    info.append(el("strong", "mcp-name", server.name), el("p", "mcp-desc small muted", server.description),
      el("p", "mcp-providers small muted", `For ${providers} sessions`), problem);
    if (server.timeout_ms) info.append(el("p", "small muted", `Execution timeout: ${server.timeout_ms / 1000}s`));
    if (Array.isArray(server.descriptors) && server.descriptors.length) {
      const details = el("details", "small muted");
      details.append(el("summary", "", `Estimated descriptor tokens: ${server.descriptor_tokens}`));
      const items = el("ul");
      for (const tool of server.descriptors) items.append(el("li", "", `${tool.name}: ~${tool.estimated_tokens} tokens${tool.large ? " (large — review if unused)" : ""}`));
      details.append(items);
      info.append(details);
    }

    const label = el("label", "mcp-switch");
    const input = el("input");
    input.type = "checkbox";
    input.role = "switch";
    input.checked = server.enabled;
    input.ariaLabel = `Enable ${server.name}`;
    const spinner = el("span", "spinner");
    spinner.hidden = true;
    spinner.ariaHidden = "true";
    label.append(input, el("span", "mcp-switch-thumb"), spinner);

    let saving = false;
    // The switch stays focusable while it saves; a second press is undone.
    input.addEventListener("change", async () => {
      const enabled = input.checked;
      if (saving) {
        input.checked = !enabled;
        return;
      }
      saving = true;
      input.ariaBusy = "true";
      spinner.hidden = false;
      fail("");
      try {
        const {servers} = await api.setMcp(server.id, enabled);
        const saved = servers.find((each) => each.id === server.id);
        input.checked = saved.enabled;
        showProblem(saved.problem);
      } catch (failure) {
        input.checked = !enabled;
        fail(failure.message);
      } finally {
        saving = false;
        input.ariaBusy = "false";
        spinner.hidden = true;
      }
    });

    row.append(info, label);
    return row;
  }

  let opening = 0;
  async function show() {
    const version = ++opening;
    fail("");
    status.textContent = "Loading…";
    list.replaceChildren();
    try {
      const {servers} = await api.listMcp();
      if (version === opening) list.replaceChildren(...servers.map(buildRow));
    } catch (failure) {
      if (version === opening) fail(failure.message);
    }
    if (version === opening) status.textContent = "";
  }

  return {show};
}
