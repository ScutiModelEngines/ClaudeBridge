// Native, explicitly approved task waves. No automatic provider or combo reordering.
export function initWorkflow({store, api}) {
  const dialog = document.createElement("dialog");
  dialog.id = "workflow-dialog";
  dialog.setAttribute("aria-labelledby", "workflow-heading");
  dialog.innerHTML = `
    <div class="row spread"><h2 id="workflow-heading">Task workflow</h2>
      <button type="button" class="icon-button modal-close" data-dismiss aria-label="Close" title="Close"><svg class="icon" aria-hidden="true"><use href="#i-close"/></svg></button></div>
    <p class="small muted" data-project></p>
    <div data-tasks></div>
    <form data-add>
      <h3>Add task</h3>
      <label>Title<input name="title" required maxlength="120" autofocus></label>
      <label>Implementation prompt<textarea name="prompt" required rows="4" maxlength="20000"></textarea></label>
      <label>Owned files (one relative path per line)<textarea name="files" required rows="2"></textarea></label>
      <label>Tier<select name="model"><option value="haiku">Light</option><option value="sonnet" selected>Standard</option><option value="opus">Heavy</option><option value="fable">Extreme</option></select></label>
      <fieldset><legend>Prerequisites</legend><div data-dependencies></div></fieldset>
      <button type="submit" class="primary">Add task</button>
    </form>
    <details><summary>Import task plan</summary>
      <form data-import>
        <label>JSON task array (dependencies name earlier task titles)<textarea name="plan" rows="5" required placeholder='[{"title":"Task","prompt":"Implement change","model":"sonnet","files":["src/file.py"],"depends_on":[]}]'></textarea></label>
        <button type="submit" class="secondary">Import plan</button>
      </form>
    </details>
    <p role="status" class="small muted" data-status></p>`;
  document.body.append(dialog);
  const find = (q) => dialog.querySelector(q);
  const form = find("[data-add]");
  let parentId, busy = false, tasks = [], requestId = 0;
  const status = (value) => { find("[data-status]").textContent = value; };
  function render() {
    const list = find("[data-tasks]"), dependencies = find("[data-dependencies]");
    const checked = new Set([...dependencies.querySelectorAll(":checked")].map(n => n.value));
    list.replaceChildren(); dependencies.replaceChildren();
    if (!tasks.length) list.textContent = "No tasks yet.";
    const waves = new Map();
    for (const task of tasks) {
      waves.set(task.id, 1 + Math.max(0, ...task.depends_on.map(id => waves.get(id) || 0)));
      const row = document.createElement("section");
      const title = document.createElement("strong"); title.textContent = task.title + " · " + task.status;
      const details = document.createElement("p"); details.className = "small muted";
      details.textContent = "Wave " + waves.get(task.id) + " · Owns: " + task.files.join(", ") +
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
  async function change(payload) {
    if (busy || !parentId) return;
    const id = parentId, stamp = ++requestId;
    busy = true; form.querySelector("button").disabled = true; render(); status("Saving…");
    try {
      const next = await api.changeWorkflow(id, payload);
      if (stamp !== requestId || id !== parentId) return;
      tasks = next;
      if (payload.action === "add") form.reset();
      if (payload.action === "import") find("[data-import]").reset();
      status("Saved.");
    } catch (error) { if (stamp === requestId) status(error.message); }
    finally { busy = false; form.querySelector("button").disabled = false; if (stamp === requestId) render(); }
  }
  form.addEventListener("submit", e => {
    e.preventDefault();
    const data = new FormData(form);
    change({action:"add", title:data.get("title"), prompt:data.get("prompt"), model:data.get("model"),
      files:String(data.get("files")).split(/\r?\n/).map(s=>s.trim()).filter(Boolean),
      depends_on:data.getAll("dependency")});
  });
  find("[data-import]").addEventListener("submit", e => {
    e.preventDefault();
    try { change({action: "import", plan: JSON.parse(new FormData(e.target).get("plan"))}); }
    catch { status("Enter a valid JSON array."); }
  });
  find("[data-dismiss]").addEventListener("click", () => dialog.close());
  return async () => {
    const id = store.state.activeId;
    if (!id || busy || !api.getWorkflow) return;
    if (parentId !== id) { form.reset(); tasks = []; }
    parentId = id;
    find("[data-project]").textContent = store.state.byId[id]?.meta.cwd || "";
    const stamp = ++requestId;
    status("Loading…"); render(); dialog.showModal();
    busy = true; form.querySelector("button").disabled = true;
    try { const next = await api.getWorkflow(id); if (stamp === requestId) { tasks = next; status(""); } }
    catch (error) { if (stamp === requestId) status(error.message); }
    finally { busy = false; form.querySelector("button").disabled = false; if (stamp === requestId) render(); }
  };
}
