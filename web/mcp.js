import {element as el, pageHead} from "./dom.mjs";

const PROVIDER_NAMES = {freellmapi: "FreeLLMAPI", omniroute: "OmniRoute"};
const CACHE_KEY = "ccb.mcp.servers";

// Last server list seen, kept across visits so the modal opens at once and the fresh list fills in behind it.
function readCache() {
  try {
    const servers = JSON.parse(localStorage.getItem(CACHE_KEY));
    return Array.isArray(servers) ? servers : null;
  } catch {
    return null;
  }
}
function writeCache(servers) {
  try { localStorage.setItem(CACHE_KEY, JSON.stringify(servers)); } catch { /* storage full or blocked: the cache is optional */ }
}

export function initMcp({api, root}) {
  const head = pageHead("mcp-head", "MCP servers");
  const error = el("p", "mcp-error small error result-note");
  error.role = "alert";
  const status = el("p", "small muted");
  status.role = "status";
  const list = el("ul", "mcp-list");
  root.replaceChildren(head, el("p", "mcp-note small muted", "Changes apply to new sessions."), error, status, list);

  let cached = readCache();
  let rendered = "";
  let saves = 0;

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
      saves++;
      input.ariaBusy = "true";
      spinner.hidden = false;
      fail("");
      try {
        const {servers} = await api.setMcp(server.id, enabled);
        cached = servers;
        writeCache(servers);
        rendered = JSON.stringify(servers);
        const saved = servers.find((each) => each.id === server.id);
        input.checked = saved.enabled;
        showProblem(saved.problem);
      } catch (failure) {
        input.checked = !enabled;
        fail(failure.message);
      } finally {
        saving = false;
        saves--;
        input.ariaBusy = "false";
        spinner.hidden = true;
      }
    });

    row.append(info, label);
    return row;
  }

  // Replace the rows only when the list changed, and keep the opened accordions open.
  function paint(servers) {
    const json = JSON.stringify(servers);
    if (json === rendered) return;
    rendered = json;
    const open = new Set([...list.querySelectorAll("li[data-id] details[open]")].map((node) => node.closest("li").dataset.id));
    list.replaceChildren(...servers.map((server) => {
      const row = buildRow(server);
      row.dataset.id = server.id;
      if (open.has(server.id)) row.querySelector("details")?.setAttribute("open", "");
      return row;
    }));
  }

  let opening = 0;
  async function show() {
    const version = ++opening;
    fail("");
    if (cached) paint(cached);
    else {
      status.textContent = "Loading…";
      list.replaceChildren();
      rendered = "";
    }
    try {
      const {servers} = await api.listMcp();
      cached = servers;
      writeCache(servers);
      // A switch being saved owns its row: its own answer repaints it.
      if (version === opening && !saves) paint(servers);
    } catch (failure) {
      if (version === opening) {
        if (cached) { status.textContent = "Could not refresh; showing the last saved list."; return; }
        fail(failure.message);
      }
    }
    if (version === opening) status.textContent = "";
  }

  return {show};
}
