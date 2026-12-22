// Native, explicitly approved task waves. No automatic provider or combo reordering.
import {effortOptions, fillModels, fillProviders, fillSelect, titleCase} from "./settings.js";
export function initWorkflow({store, api}) {
  const dialog = document.createElement("dialog");
  dialog.id = "workflow-dialog";
  dialog.dataset.size = "large";
  dialog.setAttribute("aria-labelledby", "workflow-heading");
  dialog.innerHTML = `
    <div class="row spread"><div class="row"><h2 id="workflow-heading">Task workflow</h2>
      <button type="button" class="icon-button workflow-info" popovertarget="workflow-bypass-pop" aria-label="About task permissions" title="About task permissions"><svg class="icon" aria-hidden="true"><use href="#i-info"/></svg></button>
      <div class="workflow-info-pop small" id="workflow-bypass-pop" popover>Every task session runs with bypass permissions: it makes file and shell changes without asking. Review each task's result before approving it.</div></div>
      <button type="button" class="icon-button modal-close" data-dismiss aria-label="Close" title="Close"><svg class="icon" aria-hidden="true"><use href="#i-close"/></svg></button></div>
    <div class="row workflow-bar">
      <button type="button" class="icon-button" data-view-toggle><svg class="icon" aria-hidden="true"><use href="#i-list"/></svg></button>
      <div class="mode-switch" role="group" aria-label="Add tasks">
        <button type="button" data-mode="add" aria-pressed="true">Add task</button>
        <button type="button" data-mode="import" aria-pressed="false">Import task plan</button>
      </div>
    </div>
    <p role="status" class="small muted" data-status></p>
    <div data-tasks></div>
    <form data-add>
      <div data-page="1">
        <label>Title<input name="title" required maxlength="120" placeholder="Short name, e.g. Add retry to upload" autofocus></label>
        <label>Implementation prompt<textarea name="prompt" required rows="4" maxlength="20000" placeholder="What to build, how to check it, what not to touch. Plain text."></textarea></label>
        <label>Owned files (one relative path per line)<textarea name="files" required rows="2" placeholder="src/upload.py&#10;tests/test_upload.py"></textarea></label>
      </div>
      <div data-page="2" hidden>
        <div class="workflow-choices">
          <label>Provider<select name="provider"></select></label>
          <label>Model<select name="model"></select></label>
          <label>Effort<select name="effort"></select></label>
        </div>
        <fieldset><legend>Prerequisites</legend><div data-dependencies></div></fieldset>
      </div>
      <div class="dialog-actions">
        <button type="button" class="secondary" data-back hidden>Back</button>
        <span class="small muted" data-step aria-live="polite"></span>
        <button type="button" class="primary" data-next>Next</button>
        <button type="submit" class="primary" hidden>Add task</button>
      </div>
    </form>
    <form data-import hidden>
        <label>JSON task array (dependencies name earlier task titles; provider and effort are optional)<textarea name="plan" rows="5" required placeholder='[{"title":"Task","prompt":"Implement change","model":"sonnet","provider":"codex","effort":"medium","files":["src/file.py"],"depends_on":[]}]'></textarea></label>
      <button type="submit" class="primary">Import plan</button>
    </form>
`;
  document.body.append(dialog);
  const find = (q) => dialog.querySelector(q);
  const form = find("[data-add]");
  const choices = form.elements;
  let providers = [];
  const sessionProvider = () => store.state.byId[parentId]?.meta.provider;
  function fillChoices() {
    const provider = choices.provider.value, model = choices.model.value, effort = choices.effort.value;
    fillProviders(choices.provider, providers, provider);
    // The first option follows the session: it keeps the session's provider and effort at start time.
    const own = providers.find(({id}) => id === sessionProvider())?.label ?? sessionProvider() ?? "session";
    choices.provider.prepend(new Option("Same as session (" + own + ")", ""));
    choices.provider.value = [...choices.provider.options].some(o => o.value === provider) ? provider : "";
    fillModels(choices.model, providers, choices.provider.value || sessionProvider(), model || undefined);
    fillSelect(choices.effort, [["", "Same as session"], ...effortOptions.map(v => [v, titleCase(v)])], effort);
  }
  choices.provider.addEventListener("change", () => fillModels(choices.model, providers, choices.provider.value || sessionProvider()));
  let parentId, busy = false, tasks = [], requestId = 0;
  const status = (value) => { find("[data-status]").textContent = value; };
  function render() {
    const list = find("[data-tasks]"), dependencies = find("[data-dependencies]");
    const checked = new Set([...dependencies.querySelectorAll(":checked")].map(n => n.value));
    list.replaceChildren(); dependencies.replaceChildren();
    if (!tasks.length) list.append(emptyState());
    const waves = new Map();
    for (const task of tasks) {
      waves.set(task.id, 1 + Math.max(0, ...task.depends_on.map(id => waves.get(id) || 0)));
      const row = document.createElement("section");
      const title = document.createElement("strong"); title.textContent = task.title + " · " + task.status;
      const details = document.createElement("p"); details.className = "small muted";
      details.textContent = "Wave " + waves.get(task.id) + " · " + [task.provider || "session provider", task.model, task.effort || "session effort"].join(" / ") + " · Owns: " + task.files.join(", ") +
        (task.depends_on.length ? " · After: " + task.depends_on.map(id => tasks.find(t => t.id === id)?.title || id).join(", ") : "");
      if (task.result) details.textContent += "\nConfirmed edits: " + (task.result.confirmed_edits.join(", ") || "none recorded") +
        "\nOutside ownership: " + (task.result.outside_ownership.join(", ") || "none recorded") + "\n" + task.result.scope;
      if (task.workspace_changes?.available) details.textContent += "\nGit workspace changes: " + (task.workspace_changes.files.join(", ") || "none") + "\n" + task.workspace_changes.scope;
      if (task.review) details.textContent += "\nReview: " + task.review;
      details.style.whiteSpace = "pre-wrap";
      details.style.overflowWrap = "anywhere";
      row.append(title, details);
      const buttons = document.createElement("div"); buttons.className = "row wrap";
      const addButton = (label, action, review) => {
        const button = document.createElement("button");
        button.type = "button"; button.className = "secondary"; button.textContent = label;
        button.disabled = busy;
        button.addEventListener("click", () => change({action, task_id: task.id, ...(review ? {review: review.value} : {})}));
        buttons.append(button);
      };
      if (task.status === "pending") {
        if (task.depends_on.every(id => tasks.some(t => t.id === id && t.status === "completed"))) addButton("Start task", "start");
        else { const wait = document.createElement("span"); wait.textContent = "Waiting for prerequisites"; buttons.append(wait); }
      } else if (["running", "starting", "interrupted"].includes(task.status)) {
        const review = document.createElement("textarea");
        review.rows = 2; review.maxLength = 4000; review.placeholder = "Verification or review notes (optional)";
        review.setAttribute("aria-label", "Verification or review notes for " + task.title);
        row.append(review);
        addButton("Approve completion", "complete", review);
        addButton("Reset", "reset");
        if (task.session_id) {
          const link = document.createElement("a"); const url = new URL(location.href);
          url.searchParams.set("session", task.session_id); link.href = url.href; link.textContent = "Open task session";
          buttons.append(link);
        }
      }
      row.append(buttons); list.append(row);
      const label = document.createElement("label"), box = document.createElement("input");
      box.type = "checkbox"; box.name = "dependency"; box.value = task.id; box.checked = checked.has(task.id);
      label.append(box, document.createTextNode(task.title)); dependencies.append(label);
    }
  }
  function emptyState() {
    const node = document.createElement("div");
    node.className = "workflow-empty";
    node.innerHTML = `<svg viewBox="0 0 160 124" width="176" aria-hidden="true">
      <path class="rail" d="M22 24v78" /><circle class="dot" cx="22" cy="24" r="4"/><circle class="dot" cx="22" cy="62" r="4"/><circle class="dot" cx="22" cy="100" r="4"/>
      <g class="card c1"><rect x="40" y="8" width="108" height="32" rx="7"/><circle cx="56" cy="24" r="5"/><path d="M68 20h54M68 28h34"/></g>
      <g class="card c2"><rect x="40" y="46" width="108" height="32" rx="7"/><circle cx="56" cy="62" r="5"/><path d="M68 58h46M68 66h26"/></g>
      <g class="card c3"><rect x="40" y="84" width="108" height="32" rx="7"/><circle cx="56" cy="100" r="5"/><path d="M68 96h58M68 104h40"/></g></svg>
      <p class="small">Nothing planned yet. Tasks run in waves, each after its prerequisites.</p>`;
    const create = document.createElement("button");
    create.type = "button"; create.className = "secondary"; create.textContent = "Create task";
    create.addEventListener("click", () => setView("create"));
    node.append(create);
    return node;
  }
  async function change(payload) {
    if (busy || !parentId) return;
    const id = parentId, stamp = ++requestId;
    busy = true; form.querySelector("[type=submit]").disabled = true; render(); status("Saving…");
    try {
      const next = await api.changeWorkflow(id, payload);
      if (stamp !== requestId || id !== parentId) return;
      tasks = next;
      if (payload.action === "add") { form.reset(); fillChoices(); showPage(1); }
      if (payload.action === "import") find("[data-import]").reset();
      status("Saved.");
      if (payload.action === "add" || payload.action === "import") setView("list");
    } catch (error) { if (stamp === requestId) status(error.message); }
    finally { busy = false; form.querySelector("[type=submit]").disabled = false; if (stamp === requestId) render(); }
  }
  // Page 2 opens only when page 1 is complete; Back is always open.
  let page = 1;
  const pageDone = () => ["title", "prompt", "files"].every(n => choices[n].value.trim() && choices[n].checkValidity());
  function showPage(n) {
    page = n;
    for (const node of form.querySelectorAll("[data-page]")) node.hidden = Number(node.dataset.page) !== n;
    find("[data-back]").hidden = n === 1;
    find("[data-next]").hidden = n === 2;
    form.querySelector("[type=submit]").hidden = n === 1;
    find("[data-step]").textContent = "Page " + n + " of 2";
    syncNext();
  }
  function syncNext() { find("[data-next]").disabled = !pageDone(); }
  form.addEventListener("input", syncNext);
  find("[data-back]").addEventListener("click", () => showPage(1));
  find("[data-next]").addEventListener("click", () => { if (pageDone()) { showPage(2); choices.provider.focus(); } });
  form.addEventListener("submit", e => {
    e.preventDefault();
    if (page === 1) { if (pageDone()) showPage(2); return; }
    const data = new FormData(form);
    change({action:"add", title:data.get("title"), prompt:data.get("prompt"), model:data.get("model"), provider:data.get("provider"), effort:data.get("effort"),
      files:String(data.get("files")).split(/\r?\n/).map(s=>s.trim()).filter(Boolean),
      depends_on:data.getAll("dependency")});
  });
  find("[data-import]").addEventListener("submit", e => {
    e.preventDefault();
    try { change({action: "import", plan: JSON.parse(new FormData(e.target).get("plan"))}); }
    catch { status("Enter a valid JSON array."); }
  });
  // view: the task list or the create forms; mode: which create form.
  let view = "create", mode = "add";
  const modes = dialog.querySelectorAll(".mode-switch button"), toggle = find("[data-view-toggle]");
  function applyView() {
    const listing = view === "list";
    find("[data-tasks]").hidden = !listing;
    find(".mode-switch").hidden = listing;
    form.hidden = listing || mode !== "add";
    find("[data-import]").hidden = listing || mode !== "import";
    for (const button of modes) button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
    const label = listing ? "Create task" : "Show task list";
    toggle.setAttribute("aria-label", label); toggle.title = label;
    toggle.querySelector("use").setAttribute("href", listing ? "#i-plus" : "#i-list");
  }
  const setView = (next) => { view = next; applyView(); };
  toggle.addEventListener("click", () => setView(view === "list" ? "create" : "list"));
  for (const button of modes) button.addEventListener("click", () => { mode = button.dataset.mode; applyView(); });
  showPage(1); applyView();
  find("[data-dismiss]").addEventListener("click", () => dialog.close());
  return async () => {
    const id = store.state.activeId;
    if (!id || busy || !api.getWorkflow) return;
    if (parentId !== id) { form.reset(); tasks = []; providers = []; showPage(1); }
    parentId = id;
    const stamp = ++requestId;
    status("Loading…"); render(); dialog.showModal();
    if (!providers.length) try { providers = await store.actions.loadProviders(); } catch { /* the lists stay empty; the server still checks */ }
    fillChoices();
    busy = true; form.querySelector("[type=submit]").disabled = true;
    try { const next = await api.getWorkflow(id); if (stamp === requestId) { tasks = next; status(""); setView(tasks.length ? "list" : "create"); } }
    catch (error) { if (stamp === requestId) status(error.message); }
    finally { busy = false; form.querySelector("[type=submit]").disabled = false; if (stamp === requestId) render(); }
  };
}
