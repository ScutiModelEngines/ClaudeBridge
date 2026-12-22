import "./dialog-motion.mjs";
import {canSend} from "./store.js";
import {initChatSearch} from "./chat-search.mjs";
import {pickListItem} from "./list-selection.mjs";
import {renderMarkdown} from "./markdown.mjs";
import {emptyFenceOffset, fenceEnd, fenceStart, openingFenceOffset, orphanedFenceOffsets, toMarkdown, toPromptText} from "./prompt-fences.mjs";
import {playBoot} from "./boot.mjs";
import {initWorkflow} from "./workflow.js";
import {initMcp} from "./mcp.js";
import {initConnections} from "./connections.js";
import {bindBrowse, effortMark, effortOptions, fillModels, fillProviders, fillSelect, initSettings, modeLabels, modelGroup, groupModels, modelLabel, providerGroup, providerLabel, selectableProviders, tierMark, titleCase} from "./settings.js";
import {element, highlighter, underliner, nextTab} from "./dom.mjs";
import {press, pressOnly} from "./press.mjs";

const byId = (id) => document.getElementById(id);
const setText = (id, value) => { byId(id).textContent = value; };
const stateLabels = {
  idle: "Idle", requesting: "Requesting", streaming: "Streaming",
  waiting_permission: "Awaiting permission", stopped: "Stopped", error: "Error"
};
const FREE_BY_TIER = {haiku: "freemodels-light", sonnet: "freemodels-standard", opus: "freemodels-heavy",
  fable: "freemodels-extreme"};
const messageFocusSelector = "summary, pre, .markdown-table, .message-markdown a, .copy-corner, .message-edit textarea";
const taskDone = ({status}) => status === "completed" || status === "done";

function icon(name, extra = "") {
  const ns = "http://www.w3.org/2000/svg";
  const node = document.createElementNS(ns, "svg");
  const use = document.createElementNS(ns, "use");
  node.setAttribute("class", ("icon " + extra).trim());
  node.setAttribute("aria-hidden", "true");
  use.setAttribute("href", "#i-" + name);
  node.append(use);
  return node;
}

// Follows the action-feedback skill (press.mjs). Returns null when ignored, else whether the copy worked.
async function copyWithFeedback(button, getText) {
  const result = await press(button, () => navigator.clipboard.writeText(getText()), {tip: "Copied", failTip: "Copy failed"});
  return result && result.ok;
}

// Copy icon button for a text block: put it in the block's upper right corner. Returns the button and its live status node.
function copyButton(getText, label = "Copy") {
  const button = element("button", "icon-button copy-corner");
  button.type = "button";
  button.setAttribute("aria-label", label);
  button.title = label;
  button.append(icon("copy"));
  const feedback = element("span", "sr-only");
  feedback.setAttribute("role", "status");
  let clear;
  button.addEventListener("click", async () => {
    const copied = await copyWithFeedback(button, getText);
    if (copied === null) return;
    feedback.textContent = copied ? "Copied" : "Copy failed";
    clearTimeout(clear);
    clear = setTimeout(() => { feedback.textContent = ""; }, 2000);
  });
  return [button, feedback];
}

function preformatted(text, label) {
  const pre = element("pre", "", text);
  pre.tabIndex = 0;
  pre.setAttribute("aria-label", label);
  return pre;
}

// Models link files they wrote as sandbox:/mnt/data/name or a bare relative path; route those to the session file API.
function localFileHref(href, sessionId) {
  if (!sessionId || !href) return null;
  let path;
  if (href.startsWith("sandbox:")) path = href.slice("sandbox:".length);
  else if (href.startsWith("file:")) path = href.slice("file:".length);
  else if (/^[a-zA-Z]:[\\/]/.test(href) || /^(?![a-zA-Z][\w+.-]*:|#|\/\/)/.test(href)) path = href;
  else return null;
  try { path = decodeURI(path); } catch { /* keep the raw text */ }
  path = path.replace(/^\/+/, "");
  if (!path) return null;
  return "api/sessions/" + encodeURIComponent(sessionId) + "/file?path=" + encodeURIComponent(path);
}

function markdownBlock(text, sessionId) {
  const body = element("div", "message-markdown");
  body.innerHTML = renderMarkdown(text);
  for (const link of body.querySelectorAll("a[href]")) {
    const href = localFileHref(link.getAttribute("href"), sessionId);
    if (href) link.setAttribute("href", href);
  }
  for (const pre of body.querySelectorAll("pre")) {
    pre.tabIndex = 0;
    pre.setAttribute("aria-label", "Code block");
    const block = element("div", "markdown-code");
    pre.replaceWith(block);
    block.append(pre, ...copyButton(() => pre.textContent, "Copy code"));
  }
  for (const table of body.querySelectorAll("table")) {
    const scroller = element("div", "markdown-table");
    scroller.tabIndex = 0;
    scroller.setAttribute("role", "region");
    scroller.setAttribute("aria-label", "Table");
    table.replaceWith(scroller);
    scroller.append(table);
  }
  return body;
}

function inputText(value) {
  if (typeof value === "string") return value;
  if (typeof value?.command === "string" && Object.keys(value).length === 1) return value.command;
  return value == null ? "" : JSON.stringify(value, null, 2);
}

function outputText(value) {
  if (!Array.isArray(value)) return inputText(value);
  return value.map((block) => block?.type === "text" ? block.text : inputText(block)).join("\n");
}

function linesOf(value) {
  if (!value) return [];
  const lines = value.replace(/\r\n?/g, "\n").split("\n");
  if (lines.at(-1) === "") lines.pop();
  return lines;
}

function diffFor(name, input) {
  if (!["Edit", "Write"].includes(name) || !input?.file_path) return null;
  if (name === "Edit" && (typeof input.old_string !== "string" || typeof input.new_string !== "string")) return null;
  if (name === "Write" && typeof input.content !== "string") return null;
  const before = linesOf(input.old_string);
  const after = linesOf(name === "Write" ? input.content : input.new_string);
  let prefix = 0;
  let suffix = 0;
  while (prefix < Math.min(before.length, after.length) && before[prefix] === after[prefix]) prefix++;
  while (suffix < Math.min(before.length, after.length) - prefix
    && before[before.length - 1 - suffix] === after[after.length - 1 - suffix]) suffix++;
  const removed = before.slice(prefix, before.length - suffix);
  const added = after.slice(prefix, after.length - suffix);
  const rows = [];
  const first = Math.max(0, prefix - 3);
  const ending = Math.min(3, suffix);
  const oldCount = prefix - first + removed.length + ending;
  const newCount = prefix - first + added.length + ending;
  if (removed.length || added.length) {
    rows.push(["", "", "@@ -" + (oldCount ? first + 1 : first) + "," + oldCount
      + " +" + (newCount ? first + 1 : first) + "," + newCount + " @@"]);
    for (let i = first; i < prefix; i++) rows.push([i + 1, i + 1, "  " + before[i]]);
    removed.forEach((line, i) => rows.push([prefix + i + 1, "", "- " + line, "diff-del"]));
    added.forEach((line, i) => rows.push(["", prefix + i + 1, "+ " + line, "diff-add"]));
    for (let i = 0; i < ending; i++) {
      rows.push([prefix + removed.length + i + 1, prefix + added.length + i + 1,
        "  " + after[prefix + added.length + i]]);
    }
  }
  return {path: input.file_path, added: added.length, removed: removed.length, rows};
}

function renderDiff(diff) {
  const scroll = element("div", "diff-scroll");
  scroll.tabIndex = 0;
  scroll.setAttribute("role", "region");
  scroll.setAttribute("aria-label", "Unified diff for " + diff.path);
  for (const [before, after, line, kind = ""] of diff.rows) {
    const row = element("div", ("diff-row " + kind).trim());
    row.append(element("span", "", before), element("span", "", after), element("code", "", line));
    scroll.append(row);
  }
  return scroll;
}

function resolvedTool(block, info) {
  // A streamed tool event can arrive before the assistant block supplies all its arguments.
  const input = block?.input && info?.input ? {...info.input, ...block.input} : info?.input ?? block?.input;
  return {...block, ...info, input};
}

function renderMedia(file, demoMediaUrl) {
  const tag = /\.(png|jpe?g|webp|gif)$/i.test(file) ? "img"
    : /\.(wav|mp3|ogg|flac|m4a|aac)$/i.test(file) ? "audio"
      : /\.(mp4|webm)$/i.test(file) ? "video" : null;
  if (!tag) return null;
  // `file` comes only from the media event. Demo URLs are fixed fixtures, never event-supplied URLs.
  const src = demoMediaUrl ? demoMediaUrl(file) : "api/media/" + encodeURIComponent(file);
  if (!src) return null;
  const frame = element("div", "media-card");
  const media = element(tag, "media-preview");
  if (tag === "img") media.alt = "Generated image: " + file;
  else {
    media.controls = true;
    media.preload = "metadata";
    media.setAttribute("aria-label", `Generated ${tag}: ${file}`);
  }
  media.src = src;
  frame.append(media);
  return frame;
}

function toolCard(tool, id, open, repeat = 1) {
  const name = tool.name ?? "Tool";
  const diff = diffFor(name, tool.input);
  const article = element("article", diff ? "diff-card" : "tool-card");
  const toggle = element("button", "card-toggle");
  toggle.type = "button";
  toggle.setAttribute("aria-controls", id);
  const body = element("div", "card-body");
  body.id = id;
  const state = element("span", "card-end row");
  const status = tool.is_error ? "Failed" : tool.complete ? "Complete" : "Running";
  article.dataset.status = status.toLowerCase();
  article.dataset.tool = name;
  article.dataset.repeat = repeat;
  if (diff) {
    const added = element("span", "positive mono", "+" + diff.added);
    const removed = element("span", "error mono", "−" + diff.removed);
    added.setAttribute("aria-label", diff.added + " additions");
    removed.setAttribute("aria-label", diff.removed + " deletions");
    state.append(added, removed);
    body.append(diff.rows.length ? renderDiff(diff) : element("p", "small muted", "No line changes."));
  } else {
    body.append(element("p", "small muted", "Input"), preformatted(inputText(tool.input), name + " input"));
  }
  state.append(element("span", diff && status === "Complete" ? "sr-only" : "card-status", status));
  if (tool.complete && (!diff || tool.is_error)) {
    body.append(element("p", "small " + (tool.is_error ? "error" : "muted"), "Output"),
      preformatted(outputText(tool.content), name + " output"));
  }
  const path = diff?.path ?? tool.input?.file_path;
  const compact = (path ?? tool.input?.command ?? inputText(tool.input)).toString().replace(/\s+/g, " ").trim().slice(0, 80);
  const label = element("span", "card-input mono", diff ? compact : path ?? compact);
  if (diff) label.title = diff.path;
  toggle.append(icon("chevron", "chevron"), icon(diff ? "file" : "terminal"), element("strong", "", name),
    label);
  if (repeat > 1) toggle.append(element("span", "card-repeat mono", "×" + repeat));
  toggle.append(state);
  toggle.setAttribute("aria-expanded", String(open));
  body.hidden = !open;
  article.append(toggle, body);
  return article;
}

// The one-line summary of a run, such as "Ran 2 commands, edited a file".
const toolKinds = [[["Bash", "PowerShell"], "ran", "command"], [["Edit", "Write"], "edited", "file"], [["Read"], "read", "file"]];
function runSummary(names) {
  const known = toolKinds.map(([tools, verb, noun]) => [verb, noun, names.filter((name) => tools.includes(name)).length]);
  known.push(["used", "tool", names.length - known.reduce((sum, [, , count]) => sum + count, 0)]);
  const text = known.filter(([, , count]) => count)
    .map(([verb, noun, count]) => verb + (count === 1 ? " a " + noun : " " + count + " " + noun + "s")).join(", ");
  return text ? text[0].toUpperCase() + text.slice(1) : "Thought process";
}

function syncChildren(parent, nodes) {
  // Stale children go first: moving a kept node, even back to its place, drops hover and a press in progress.
  const keep = new Set(nodes);
  for (const child of [...parent.children]) if (!keep.has(child)) child.remove();
  for (const [index, node] of nodes.entries()) {
    if (node !== parent.children[index]) parent.insertBefore(node, parent.children[index] ?? null);
  }
}

function arranged(items, order, key) {
  const ranks = new Map(order.map((id, index) => [id, index]));
  return [...items].sort((a, b) => (ranks.get(key(a)) ?? ranks.size) - (ranks.get(key(b)) ?? ranks.size));
}

function moveBefore(items, source, target, after = false) {
  const remaining = items.filter((item) => item !== source);
  remaining.splice(remaining.indexOf(target) + Number(after), 0, source);
  return remaining;
}

function replaceReordered(parent, nodes, animate) {
  const before = new Map();
  if (animate) for (const node of parent.children) before.set(node.dataset.positionKey, node.getBoundingClientRect());
  parent.replaceChildren(...nodes);
  if (animate) for (const node of nodes) {
    const old = before.get(node.dataset.positionKey);
    if (!old || (!old.width && !old.height)) continue;
    const {left, top} = node.getBoundingClientRect();
    if (left !== old.left || top !== old.top) {
      node.animate([{transform: `translate(${old.left - left}px, ${old.top - top}px)`}, {transform: "none"}],
        {duration: 180, easing: "ease-out"});
    }
  }
}

function bindReorder(container, axis, drop) {
  const zone = axis === "x" ? container.closest(".tabs") ?? container : container;
  let source;
  let marker;
  let slot;
  let dragItem;
  let sourceGroupRect;
  let layoutAnimations = [];
  let tabPoints = [];

  function clearMarker() {
    if (marker) delete marker.dataset.dropPosition;
    marker = undefined;
  }
  function reflow(change) {
    const before = new Map([...container.children].filter((el) => el.getClientRects().length)
      .map((el) => [el, el.getBoundingClientRect()]));
    change();
    for (const animation of layoutAnimations) animation.cancel();
    layoutAnimations = [];
    if (axis !== "x") return;
    for (const [el, old] of before) {
      if (!el.isConnected || !el.getClientRects().length) continue;
      const now = el.getBoundingClientRect();
      const dx = old.left - now.left;
      if (Math.abs(dx) > 1) layoutAnimations.push(el.animate(
        [{transform: `translateX(${dx}px)`}, {transform: "none"}], {duration: 160, easing: "ease-out"}));
    }
  }
  function removeSlot() {
    if (slot?.isConnected) reflow(() => slot.remove());
  }
  function discardSlot() {
    for (const animation of layoutAnimations) animation.cancel();
    layoutAnimations = [];
    slot?.remove();
    slot = undefined;
  }
  function clearDrag() {
    dragItem?.classList.remove("tab-dragging");
    dragItem = undefined;
    sourceGroupRect = undefined;
    delete container.dataset.dragging;
    discardSlot();
    tabPoints = [];
  }
  function placeSlot(point) {
    if (!slot) return;
    if (point.position === "merge") { removeSlot(); return; }
    const flowTarget = point.target.closest(".tab-stack") ?? point.target;
    const ref = point.position === "after" ? flowTarget.nextElementSibling : flowTarget;
    if (slot.isConnected && (ref === slot || slot.nextElementSibling === ref)) return;
    const entering = !slot.isConnected;
    reflow(() => container.insertBefore(slot, ref));
    if (entering) slot.animate([{opacity: 0}, {opacity: 1}], {duration: 140, easing: "ease-out"});
  }
  function captureTabPoints() {
    tabPoints = [
      ...[...container.querySelectorAll(".tab[data-drop-id]")],
      ...[...container.querySelectorAll(".tab-stack[data-drop-id]")]
    ].map((el) => ({el, rect: el.getBoundingClientRect()}));
  }
  function targetAt(event) {
    if (axis === "x") {
      if (!source) return null;
      const x = event.clientX;
      const ungroup = Boolean(sourceGroupRect && (x < sourceGroupRect.left || x > sourceGroupRect.right));
      for (const {el, rect} of tabPoints) {
        if (x <= rect.left || x >= rect.right || el.dataset.dropId === source) continue;
        const ratio = (x - rect.left) / rect.width;
        const position = el.dataset.dropId.startsWith("tab:") && ratio >= 0.25 && ratio <= 0.75
          ? "merge" : ratio >= 0.5 ? "after" : "before";
        return {target: el, position, ungroup};
      }
      const others = tabPoints.filter(({el}) => el.dataset.dropId !== source);
      if (!others.length) return null;
      const first = others.reduce((best, point) => point.rect.left < best.rect.left ? point : best);
      if (x < first.rect.left) return {target: first.el, position: "before", ungroup};
      const last = others.reduce((best, point) => point.rect.right > best.rect.right ? point : best);
      if (x > last.rect.right) return {target: last.el, position: "after", ungroup};
      return null;
    }
    const target = event.target.closest("[data-drop-id]");
    if (!source || !target || target.dataset.dropId === source) return null;
    const rect = target.getBoundingClientRect();
    const ratio = (event.clientY - rect.top) / rect.height;
    return {target, position: ratio >= 0.5 ? "after" : "before"};
  }
  zone.addEventListener("dragstart", (event) => {
    source = event.target.closest("[data-drag-id]")?.dataset.dragId;
    if (!source) return;
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", source);
    if (axis === "x") {
      const dragEl = event.target.closest("[data-drag-id]");
      const item = (source.startsWith("group:") ? dragEl.closest(".tab-stack") : dragEl.closest(".tab")) ?? dragEl;
      const stack = source.startsWith("tab:") ? dragEl.closest(".tab-stack") : null;
      sourceGroupRect = stack?.getBoundingClientRect();
      const rect = item.getBoundingClientRect();
      const style = getComputedStyle(item);
      slot = document.createElement("div");
      slot.className = "tab-drop-placeholder";
      slot.setAttribute("aria-hidden", "true");
      slot.style.width = `${rect.width}px`;
      slot.style.height = `${rect.height}px`;
      slot.style.marginBlockStart = style.marginBlockStart;
      slot.style.marginBlockEnd = style.marginBlockEnd;
      slot.style.borderRadius = style.borderRadius;
      const host = item.parentElement === container ? item : item.closest(".tab-stack");
      dragItem = item;
      container.dataset.dragging = "";
      captureTabPoints();
      // Swap the source for the placeholder after the browser has taken its drag image.
      setTimeout(() => {
        if (dragItem !== item || !slot) return;
        if (host?.parentElement === container && !slot.isConnected) container.insertBefore(slot, host);
        item.classList.add("tab-dragging");
      }, 0);
    }
  });
  zone.addEventListener("dragover", (event) => {
    const point = targetAt(event);
    if (!point) { clearMarker(); return; }
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    if (marker !== point.target) clearMarker();
    marker = point.target;
    marker.dataset.dropPosition = point.position;
    if (axis === "x") placeSlot(point);
  });
  zone.addEventListener("dragleave", (event) => {
    if (!zone.contains(event.relatedTarget)) { clearMarker(); removeSlot(); }
  });
  zone.addEventListener("drop", (event) => {
    const point = targetAt(event);
    clearMarker();
    const sourceId = source;
    if (!point) return;
    event.preventDefault();
    const tabDrag = axis === "x";
    drop(sourceId, point.target.dataset.dropId, point.position, Boolean(point.ungroup));
    source = undefined;
    if (tabDrag) clearDrag();
  });
  zone.addEventListener("dragend", (event) => {
    const sourceId = source;
    const outside = Boolean(sourceGroupRect && (event.clientX < sourceGroupRect.left || event.clientX > sourceGroupRect.right
      || event.clientY < sourceGroupRect.top || event.clientY > sourceGroupRect.bottom));
    source = undefined;
    clearMarker();
    if (axis === "x") {
      clearDrag();
      if (sourceId && outside) drop(sourceId, null, null, true);
    }
  });
}

function dateOf(value) {
  return new Date(typeof value === "number" ? value * 1000 : value);
}

const money = (value) => value == null ? "—" : "$" + Number(value).toFixed(3);
const elapsed = (value) => {
  const seconds = Math.max(0, Math.floor(value ?? 0));
  return [Math.floor(seconds / 60), seconds % 60].map((part) => String(part).padStart(2, "0")).join(":");
};

// 266 s reads "4m 26s"; the clock time is the browser's own.
const rateLabel = (rate) => `${Math.round(rate)} tok/s`;
const spoken = (value) => {
  const seconds = Math.max(0, Math.round(value ?? 0));
  const [hours, minutes] = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60];
  return hours ? `${hours}h ${minutes}m` : minutes ? `${minutes}m ${seconds % 60}s` : `${seconds}s`;
};
const clock = (seconds) => dateOf(seconds).toLocaleTimeString(undefined, {hour: "numeric", minute: "2-digit"});

export function initChat(store, api, fake) {
  const {state, actions, dispatch} = store;
  const active = () => state.byId[state.activeId];
  const labelProvider = (id) => providerLabel(id, state.providers);
  const workspace = document.querySelector(".workspace");
  const panel = byId("side-panel");
  const openWorkflow = initWorkflow({store, api});
  panel.addEventListener("click", e => { if (e.target.closest("#action-workflow")) openWorkflow(); });
  const sheet = byId("environment-sheet");
  const panelTabs = [...byId("side-panel-tabs").querySelectorAll("[role=tab]")];
  const panelButton = byId("panel-button");
  const panelPrefsKey = fake ? "bridge-demo-panel" : "bridge-ui-panel";
  let panelPrefs = {};
  try { panelPrefs = JSON.parse(localStorage.getItem(panelPrefsKey) ?? "{}") ?? {}; } catch { /* defaults */ }
  let panelMode = panelPrefs.mode === "activity" ? "activity" : "sessions";
  const narrow = matchMedia("(width < 700px)");
  // the panel always starts collapsed; only its mode is remembered
  const thread = byId("thread");
  const history = byId("history");
  const search = initChatSearch(thread, history);
  const jump = byId("jump-latest");
  const prompt = byId("prompt");
  const promptHint = prompt.placeholder;
  const slash = byId("slash-menu");
  const slashSkills = byId("slash-skills");
  let commandButtons = Array.from(slash.querySelectorAll("button"));
  let slashActive = null;
  let acceptingSlash = false;
  let promptHistory = null;
  const historyCount = byId("prompt-history-count");
  function syncPromptHistoryIndicator(entries) {
    const list = promptHistory ? (entries ?? promptHistoryEntries()) : [];
    if (!promptHistory || !list.length) {
      historyCount.hidden = true;
      historyCount.textContent = "";
      historyCount.removeAttribute("title");
      historyCount.removeAttribute("aria-label");
      return;
    }
    const index = Math.max(0, Math.min(promptHistory.index, list.length - 1));
    const older = index;
    const newer = list.length - 1 - index;
    historyCount.hidden = false;
    historyCount.textContent = `History ${index + 1} / ${list.length}`;
    historyCount.title = `${older} older · ${newer} newer`;
    historyCount.setAttribute("aria-label", `History message ${index + 1} of ${list.length}, ${older} older, ${newer} newer`);
  }
  function resetPromptHistory() {
    promptHistory = null;
    syncPromptHistoryIndicator();
  }

  // Scroll fades go on the content inside a framed container, so borders and rounded corners stay untouched.
  const menuContent = (menu) => menu.querySelector(":scope > .menu-body") ?? menu;

  // The same sliding highlight as the side-panel tools, in every dropdown menu (the slash menu has its own keyboard highlight).
  const menuHighlights = new WeakMap();
  const hoverMenu = (event) => {
    const button = event.target instanceof Element ? event.target.closest(".menu:not(#slash-menu) button") : null;
    const menu = (button ?? event.target)?.closest?.(".menu:not(#slash-menu)");
    if (!menu) return;
    if (!button && event.type === "pointerover") return; // a gap between items keeps the last highlight
    if (!menuHighlights.has(menu)) menuHighlights.set(menu, highlighter(menuContent(menu), "menu-indicator"));
    menuHighlights.get(menu).move(event.type === "pointerover" && event.pointerType !== "touch" ? button : null);
  };
  document.addEventListener("pointerover", hoverMenu);
  document.addEventListener("pointerout", (event) => {
    const menu = event.target instanceof Element ? event.target.closest(".menu:not(#slash-menu)") : null;
    if (menu && !menu.contains(event.relatedTarget)) hoverMenu(event);
  });
  document.addEventListener("toggle", (event) => {
    if (event.newState === "closed" && event.target.matches?.(".menu")) menuHighlights.get(event.target)?.move(null);
    // Availability changes while the page is open (a FreeRouter route reaches or leaves its limit): ask again.
    if (event.newState === "open" && ["provider-menu", "model-menu"].includes(event.target.id)) {
      actions.loadProviders({refresh: true}).catch(() => {});
    }
  }, true);
  function wrapScrollBody(container, className) {
    const body = element("div", className);
    body.append(...container.childNodes);
    container.append(body);
    return body;
  }
  for (const menu of document.querySelectorAll(".menu")) wrapScrollBody(menu, "menu-body");
  const workflowDialog = byId("workflow-dialog");
  if (workflowDialog && !workflowDialog.querySelector(":scope > .dialog-body")) wrapScrollBody(workflowDialog, "dialog-body");

  function setupScrollFade(element) {
    const update = () => {
      const scrollable = element.scrollHeight - element.clientHeight > 1;
      element.toggleAttribute("data-fade-top", scrollable && element.scrollTop > 1);
      element.toggleAttribute("data-fade-bottom", scrollable && element.scrollTop + element.clientHeight < element.scrollHeight - 1);
    };
    const resize = new ResizeObserver(update);
    const observeChildren = () => {
      resize.disconnect();
      resize.observe(element);
      for (const child of element.children) resize.observe(child);
    };
    observeChildren();
    element.addEventListener("scroll", update, {passive: true});
    new MutationObserver(() => { observeChildren(); update(); }).observe(element, {childList: true});
    update();
  }
  document.querySelectorAll(".thread, .side-panel > [role=tabpanel], #welcome, #cli-list, .attachment-preview-body, .waiting-list, .menu-body, #workflow-dialog > .dialog-body").forEach(setupScrollFade);

  // MCP servers (#mcp) and Connections (#providers) are modals over the chat view, so the chat keeps its state.
  const app = document.querySelector(".app");
  const mcpPage = byId("mcp-page");
  const providersPage = byId("providers-page");
  const onMcp = () => mcpPage.open;
  const onProviders = () => providersPage.open;
  let mcp = null;
  let connections = null;

  // Refresh the shared catalog used by the composer, new tabs, and defaults after a connection changes.
  const refreshProviders = () => actions.loadProviders({refresh: true});

  // Closing a modal (Esc, backdrop, Close) clears its hash; a close caused by a hash change finds it already moved.
  mcpPage.addEventListener("close", () => { if (location.hash === "#mcp") location.hash = ""; });
  providersPage.addEventListener("close", () => { if (location.hash.startsWith("#providers")) location.hash = ""; });

  function syncOverlay() {
    const mcpOpen = location.hash === "#mcp";
    const providersOpen = location.hash.startsWith("#providers");
    if (!mcpOpen && onMcp()) mcpPage.close();
    if (!providersOpen && onProviders()) providersPage.close();
    if (mcpOpen === onMcp() && providersOpen === onProviders()) return;
    if ((mcpOpen || providersOpen) && sheet.open) showPanel(false);
    syncPanel();
    if (mcpOpen) {
      if (!mcp) {
        mcp = initMcp({api, root: mcpPage});
        setupScrollFade(mcpPage.querySelector(".mcp-list"));
      }
      mcpPage.showModal();
      mcp.show();
    } else {
      if (!connections) {
        connections = initConnections({api, root: providersPage, refreshProviders, askConfirm});
        setupScrollFade(providersPage.querySelector(".connections-detail"));
      }
      providersPage.showModal();
      connections.show();
    }
  }

  // Attachments wait as tiles above the box: a picture as a thumbnail, a text file as a chip. They go with the next
  // message of that session; a picture is sent as data, a text file is written into the message.
  const attachments = new Map();
  const limits = {count: 5, image: 5_000_000, text: 200_000};
  const imageTypes = ["image/png", "image/jpeg", "image/gif", "image/webp"];
  const attachmentPreview = byId("attachment-preview");
  const attachmentType = (file) => file.media_type ?? file.type ?? "text/plain";
  let previewAttachment;
  function showAttachmentPreview(file) {
    previewAttachment = file;
    byId("attachment-preview-name").textContent = file.name;
    const body = byId("attachment-preview-body");
    if (file.data) {
      const image = element("img");
      image.src = "data:" + attachmentType(file) + ";base64," + file.data;
      image.alt = file.name;
      body.replaceChildren(image);
    } else body.replaceChildren(element("pre", "", file.text ?? ""));
    if (!attachmentPreview.open) attachmentPreview.showModal();
  }
  const copyLink = byId("info-link-copy");
  copyLink.addEventListener("click", async () => {
    if (await copyWithFeedback(copyLink, () => byId("info-link").value) === false) byId("info-link").select();
  });
  byId("attachment-preview-download").addEventListener("click", (event) => {
    if (!previewAttachment) return;
    press(event.currentTarget, () => {
    const file = previewAttachment;
    let href;
    let created = false;
    if (file.data) href = "data:" + attachmentType(file) + ";base64," + file.data;
    else {
      href = URL.createObjectURL(new Blob([file.text ?? ""], {type: "text/plain"}));
      created = true;
    }
    const link = element("a");
    link.href = href;
    link.download = file.name || "attachment";
    link.hidden = true;
    document.body.append(link);
    link.click();
    link.remove();
    if (created) setTimeout(() => URL.revokeObjectURL(href), 1000);
    }, {done: "Saved", fail: "Failed"});
  });
  // Buttons that hide or remove themselves on press get the press animation only.
  document.addEventListener("click", (event) => {
    const button = event.target.closest("#chat-save, #sessions-delete, #sessions-clear, #dismiss-banner, [data-permission], #cli-delete, #confirm-yes");
    if (button) pressOnly(button);
  }, true);
  function attachmentTile(file, tag = "div", removable = false) {
    const tile = element(tag, (file.data ? "tile picture" : "tile") + (removable ? "" : " no-remove"));
    const preview = element("button", "tile-preview");
    preview.type = "button";
    preview.title = "Preview " + file.name;
    preview.setAttribute("aria-label", "Preview " + file.name);
    if (file.data) {
      const image = element("img");
      image.src = "data:" + attachmentType(file) + ";base64," + file.data;
      image.alt = file.name;
      preview.append(image);
    } else preview.append(icon("file", "muted"), element("span", "tile-name", file.name));
    preview.addEventListener("click", () => showAttachmentPreview(file));
    tile.append(preview);
    return tile;
  }
  function renderTiles() {
    const list = attachments.get(state.activeId) ?? [];
    const tiles = byId("tiles");
    tiles.hidden = !list.length;
    tiles.replaceChildren(...list.map((file, index) => {
      const tile = attachmentTile(file, "li", true);
      const remove = element("button", "icon-button tile-remove");
      remove.type = "button";
      remove.setAttribute("aria-label", "Remove " + file.name);
      remove.title = "Remove " + file.name;
      remove.append(icon("close"));
      remove.addEventListener("click", () => {
        list.splice(index, 1);
        renderTiles();
        prompt.focus();
      });
      tile.append(remove);
      return tile;
    }));
  }
  async function addFiles(files) {
    const id = state.activeId;
    if (id === null || !files.length) return;
    const list = attachments.get(id) ?? [];
    const skipped = [];
    for (const file of files) {
      if (list.length >= limits.count) { skipped.push(file.name); continue; }
      try {
        if (imageTypes.includes(file.type) && file.size <= limits.image) {
          const bytes = new Uint8Array(await file.arrayBuffer());
          let binary = "";
          for (let i = 0; i < bytes.length; i += 32768) binary += String.fromCharCode(...bytes.subarray(i, i + 32768));
          list.push({name: file.name || "picture", type: file.type, data: btoa(binary)});
        } else if (!file.type.startsWith("image/") && file.size <= limits.text) {
          const body = await file.text();
          if (body.includes("\0")) throw new Error("binary");
          list.push({name: file.name, text: body});
        } else skipped.push(file.name);
      } catch { skipped.push(file.name); }
    }
    attachments.set(id, list);
    renderTiles();
    if (skipped.length) taskNote("Not attached: " + skipped.join(", ") + " (too many, too large, or not text or a picture).", false);
  }

  // The box is styled while you type: a mirror behind the transparent textarea paints /commands and @paths as chips,
  // `code`, **bold** and *italic*. It changes colour and background only, never the width of a letter, so the caret
  // stays where the text is.
  const mirror = byId("prompt-mirror");
  const valueProperty = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value");
  const editorText = () => valueProperty.get.call(prompt);
  const tokens = /(^\u2063[^\u2063\u2064]*\u2064$|^```[^\n]*(?:\n(?:[^\n]*\n)*?```[^\n]*|(?:\n[\s\S]*)?(?![\s\S])))|(^\/[\w:-]+)|(@[^\s@]+)|(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\s][^*\n]*\*)/gm;
  const tokenClass = ["tok-fence", "chip command", "chip mention", "tok-code", "tok-bold", "tok-italic"];
  function slashSuggestion() {
    if (prompt.disabled || !slash.matches(":popover-open")) return null;
    const focus = document.activeElement;
    const inPrompt = focus === prompt;
    if (!inPrompt && !slash.contains(focus)) return null;
    const text = editorText();
    const caret = inPrompt ? prompt.selectionStart : text.length;
    if (inPrompt && (prompt.selectionEnd !== caret || caret !== text.length)) return null;
    let start, typed;
    if (/^[ \t]*$/.test(text)) {
      start = text.length;
      typed = "";
    } else if (/^[ \t]*\/[\w:-]*$/.test(text)) {
      typed = text.slice(text.lastIndexOf("/"));
      start = text.length - typed.length;
    } else return null;
    const prefix = typed.toLowerCase();
    const command = slashActive && !slashActive.hidden && slashActive.dataset.command.toLowerCase().startsWith(prefix)
      ? slashActive
      : commandButtons.find((option) => !option.hidden && option.dataset.command.toLowerCase().startsWith(prefix));
    if (!command) return null;
    const value = command.dataset.command;
    if (value.length <= typed.length) return null;
    return {start, end: caret, text: value, suffix: value.slice(typed.length)};
  }
  function renderMirror() {
    const text = editorText();
    const nodes = [];
    let last = 0;
    let afterFence = false;
    for (const match of text.matchAll(tokens)) {
      // The block already starts the next line, so skip its closing line break.
      const start = last + Number(afterFence);
      if (match.index > start) nodes.push(text.slice(start, match.index));
      const kind = match.findIndex((part, i) => i > 0 && part !== undefined) - 1;
      const span = element("span", tokenClass[kind]);
      if (match[0].startsWith(fenceStart)) {
        const code = match[0].slice(1, -1);
        span.textContent = code && !code.endsWith("\n") ? code : code + "\u200b";
      } else if (kind === 0) {
        // Reserve space for hidden delimiters so the mirror lines up with the textarea caret.
        const lines = match[0].split("\n");
        const closed = lines.length > 1 && /^```/.test(lines[lines.length - 1]);
        lines.forEach((line, i) => {
          if (i) span.append("\n");
          if (i === 0 || (closed && i === lines.length - 1)) {
            const delimiter = line.match(/^`+/)[0];
            span.append(element("span", "fence-mark", delimiter), line.slice(delimiter.length));
          } else span.append(line);
        });
        if (match[0].endsWith("\n")) span.append("\u200b");
      } else span.textContent = match[0];
      nodes.push(span);
      last = match.index + match[0].length;
      afterFence = kind === 0;
    }
    if (!afterFence || last < text.length) {
      nodes.push(text.slice(last + Number(afterFence)) + "\u200b"); // keeps a trailing newline's line
    }
    const suggestion = slashSuggestion();
    if (suggestion) nodes.push(element("span", "prompt-suggestion", suggestion.suffix));
    mirror.replaceChildren(...nodes);
    mirror.scrollTop = prompt.scrollTop;
  }
  document.addEventListener("selectionchange", () => {
    if (document.activeElement === prompt) renderMirror();
  });
  prompt.addEventListener("focus", renderMirror);
  prompt.addEventListener("blur", () => requestAnimationFrame(renderMirror));
  // The textarea edits compact blocks. Drafts and messages still use Markdown.
  Object.defineProperty(prompt, "value", {
    configurable: true,
    get() { return toMarkdown(editorText()); },
    set(next) {
      valueProperty.set.call(this, toPromptText(String(next ?? "").replace(/\r\n?/g, "\n")));
      renderMirror();
    }
  });

  function promptInsertionCaret(text, caret) {
    if (text[caret] === fenceStart) return caret + 1;
    if (text[caret - 1] === fenceEnd) return caret - 1;
    return caret;
  }

  prompt.addEventListener("beforeinput", (event) => {
    const caret = prompt.selectionStart;
    if (event.isComposing || prompt.selectionEnd !== caret) return;
    const text = editorText();
    if (event.inputType === "deleteContentBackward") {
      const start = emptyFenceOffset(text, caret);
      if (start !== -1 && event.cancelable) {
        event.preventDefault();
        prompt.setRangeText("", start, start + 2, "start");
        prompt.dispatchEvent(new Event("input", {bubbles: true}));
      } else if (text[caret - 1] === fenceEnd) prompt.setSelectionRange(caret - 1, caret - 1);
    } else if (event.inputType === "insertText" || event.inputType === "insertFromPaste") {
      const insertion = promptInsertionCaret(text, caret);
      if (insertion !== caret) prompt.setSelectionRange(insertion, insertion);
    }
  });

  prompt.addEventListener("input", (event) => {
    resetPromptHistory();
    if (!event.isComposing) {
      for (const offset of orphanedFenceOffsets(editorText())) {
        prompt.setRangeText("", offset, offset + 1, "preserve");
      }
      const caret = prompt.selectionStart;
      if (event.inputType === "insertText" && event.data?.includes("`") && prompt.selectionEnd === caret) {
        const start = openingFenceOffset(editorText(), caret);
        if (start !== -1) {
          prompt.setRangeText(fenceStart + fenceEnd, start, caret, "start");
          prompt.setSelectionRange(start + 1, start + 1);
        }
      }
    }
    renderMirror();
  });

  const promptClipboardText = (text) => toMarkdown(text).replace(/[\u2063\u2064]/g, "");

  function copyPrompt(event) {
    const {selectionStart, selectionEnd} = prompt;
    const selection = editorText().slice(selectionStart, selectionEnd);
    if (!/[\u2063\u2064]/.test(selection) || !event.clipboardData) return;
    event.clipboardData.setData("text/plain", promptClipboardText(selection));
    event.preventDefault();
    if (event.type === "cut" && !prompt.disabled) {
      prompt.setRangeText("", selectionStart, selectionEnd, "start");
      prompt.dispatchEvent(new Event("input", {bubbles: true}));
    }
  }
  prompt.addEventListener("copy", copyPrompt);
  prompt.addEventListener("cut", copyPrompt);
  prompt.addEventListener("scroll", () => { mirror.scrollTop = prompt.scrollTop; });
  const send = byId("send");
  const sessions = byId("sessions");
  const newDialog = byId("new-session");
  const form = byId("new-form");
  const fields = form.elements;
  const settings = initSettings({store, api, dialog: byId("settings-dialog")});
  const settingsForm = byId("settings-dialog").querySelector("form");
  const settingsProvider = settingsForm.elements.default_provider;
  const settingsModel = settingsForm.elements.default_model;
  function syncSettingsModels() {
    if (!settingsProvider || !settingsModel) return;
    const row = state.providers.find(({id}) => id === settingsProvider.value);
    const unavailable = new Set(row?.unavailable_models ?? []);
    for (const option of settingsModel.options) {
      option.disabled = unavailable.has(option.value);
      if (row?.id === "freemodels" && option.value) {
        const label = modelLabel(state.providers, row.id, option.value) + (option.disabled ? " (Unavailable)" : "");
        if (option.textContent !== label) option.textContent = label;
      }
    }
    if (row?.id === "freemodels" && settingsModel.selectedOptions[0]?.disabled) {
      const options = [...settingsModel.options];
      const pick = options.find((option) => option.value === "freemodels-standard" && !option.disabled)
        ?? options.find((option) => !option.disabled);
      settingsModel.value = pick?.value ?? "";
    }
  }
  settingsProvider?.addEventListener("change", syncSettingsModels);
  if (settingsModel) new MutationObserver(syncSettingsModels).observe(settingsModel, {childList: true});
  const drafts = new Map();
  const sendingDrafts = new Map();
  const pending = new Map();
  const expanded = new Set();
  const messages = new Map();
  const cards = new Map();
  const mediaPreviews = new Map();
  function previewsFor(calls) {
    const nodes = [];
    for (const {toolId, info} of calls) {
      const file = info?.media?.file;
      if (!file) continue;
      let preview = mediaPreviews.get(toolId);
      if (preview?.file !== file) {
        preview = {file, node: renderMedia(file, fake ? api.demoMediaUrl : undefined)};
        mediaPreviews.set(toolId, preview);
      }
      if (preview.node) nodes.push(preview.node);
    }
    return nodes;
  }
  // One fold per run of tool-only messages, keyed by the run's first message. `chosen` is the user's open/closed pick.
  const folds = new Map();
  const toolOnly = (message) => message?.role === "assistant" && message.blocks?.some((block) => block?.type === "tool_use")
    && message.blocks.every((block) => !block || block.type === "tool_use" || block.type === "thinking"
      || (block.type === "text" && !(block.text ?? "").trim()));

  function foldFor(key) {
    let fold = folds.get(key);
    if (!fold) {
      const summary = element("summary");
      const body = element("div", "activity");
      body.setAttribute("aria-label", "Tool calls and file changes");
      const node = element("details", "activity-group");
      node.append(summary, body);
      fold = {node, summary, body, chosen: undefined};
      summary.addEventListener("click", () => { fold.chosen = !node.open; });
      folds.set(key, fold);
    }
    return fold;
  }
  let currentId;
  let currentSession;
  let permission;
  let shownResult;
  let resultTimer;
  let resultGone = false;
  let lastTodos;
  let lastHistory;
  let lastRows;
  const pickedSessions = new Set();
  let matchingSessionIds = new Set();
  let sessionSelectionAnchor;
  let lastChoices;
  let messageIndex = 0;
  let startedAt;
  let initialViewport = innerHeight;
  let viewportFrame;
  let renderFrame;
  let initialError = "";
  let sessionLoading = true;
  const CHAT_TITLE_LIMIT = 80;
  let renaming = false;
  let editing = null; // {messageId, text} while a user message is edited in place

  const busy = () => ["requesting", "streaming"].includes(active()?.status);
  const waiting = () => active()?.status === "waiting_permission" || Boolean(active()?.pendingPermission);
  const actionPending = (kind) => pending.get(state.activeId)?.has(kind);

  function alertFailure(error, id = state.activeId) {
    if (id !== null && state.byId[id]) {
      state.byId[id].notice = {type: "error", text: error.message};
    } else {
      initialError = error.message;
    }
    scheduleRender();
  }

  function syncComposer() {
    // A permission request or a starting turn never blocks typing or sending: the message joins the running turn.
    const lock = !active();
    // While a turn runs the button stops it, until something is typed to send.
    const stops = busy() && !prompt.value.trim();
    const name = stops ? "Stop response" : "Send message";
    const spinner = active()?.starting || actionPending("send") || actionPending("stop");
    prompt.disabled = lock;
    byId("composer").setAttribute("aria-disabled", String(lock));
    prompt.placeholder = waiting() ? "Answer the permission request, or type to add to the turn"
      : busy() ? "Enter to send now, Ctrl+Enter to queue" : promptHint;
    renderWaiting();
    for (const id of ["add-button", "mic"]) byId(id).disabled = lock;
    send.disabled = lock || (!spinner && !busy() && !prompt.value.trim());
    // The spinner only blocks the button while it acts as the stop button (nothing typed).
    send.setAttribute("aria-disabled", String(Boolean(send.disabled || (spinner && !prompt.value.trim()))));
    send.toggleAttribute("aria-busy", Boolean(spinner));
    // While a turn runs the button shows the spinner and turns into the stop button on hover (CSS, [data-stops]).
    send.toggleAttribute("data-stops", stops && !spinner);
    send.querySelector("svg").toggleAttribute("hidden", Boolean(spinner));
    byId("send-spinner").hidden = !(spinner || stops);
    send.querySelector("use").setAttribute("href", stops ? "#i-stop" : "#i-send");
    send.setAttribute("aria-label", name);
    send.title = name;
    if (lock && slash.matches(":popover-open")) slash.hidePopover();
  }

  let waitingShown;
  function renderWaiting() {
    const items = active()?.waiting ?? [];
    if (items === waitingShown) return;
    waitingShown = items;
    const list = byId("waiting-list");
    list.hidden = !items.length;
    list.replaceChildren(...items.map((item) => {
      const row = element("li");
      const text = element("span", "waiting-text", item.text);
      text.title = item.text;
      row.append(element("span", "small muted", item.mode === "queue" ? "Queued" : "Sending"), text);
      // What is already inside the turn cannot be taken back.
      if (item.mode === "queue") {
        row.append(
          actionButton("edit", "Edit queued message", () => {
            prompt.value = [item.text, prompt.value].filter(Boolean).join("\n");
            syncComposer();
            prompt.focus();
            runAction("unqueue", () => actions.unqueue(item.id));
          }),
          actionButton("close", "Remove from queue", () => runAction("unqueue", () => actions.unqueue(item.id)))
        );
        if (!item.text.startsWith("/")) row.append(actionButton("steer", "Steer into current turn", () => runAction("steer", () => actions.steer(item.id))));
      }
      return row;
    }));
  }

  function setStatus() {
    const session = active();
    const usage = session?.usage;
    setText("band-mode", labelProvider(session?.meta.provider) || "—");
    // Claude Code prices every answer at Anthropic's rates, which means nothing for Codex or a router.
    const priced = session?.meta.provider === "claude" ? usage : null;
    setText("total-cost", money(priced?.cost_usd));
    setText("last-cost", money(priced?.last_cost_usd));
    startedAt = session?.startedAt ?? session?.startingAt;
    setText("elapsed", session ? elapsed(startedAt != null ? (Date.now() - startedAt) / 1000 : usage.duration_s) : "—");
    const connection = session?.connection;
    const label = sessionLoading ? "Loading sessions" : !session ? "No session"
      : session.starting ? "Starting" : waiting() ? "Awaiting permission" : busy() ? "Working" : connection === "closed" ? "Disconnected"
      : connection === "reconnecting" ? "Reconnecting" : connection === "connecting" ? "Connecting"
      : session.backgroundTasks ? "Background work in progress"
      : session.status === "idle" ? "Ready" : stateLabels[session.status];
    if (byId("run-label").textContent !== label) setText("run-label", label);
  }

  let bannerTimer = 0;
  let bannerNotice;
  function renderBanner() {
    const notice = active()?.notice ?? (initialError ? {type: "error", text: initialError} : null);
    const banner = byId("banner");
    banner.hidden = !notice;
    if (notice !== bannerNotice) {
      bannerNotice = notice;
      clearTimeout(bannerTimer);
      bannerTimer = 0;
      if (notice?.text === "Resumed session.") {
        const id = state.activeId;
        bannerTimer = setTimeout(() => {
          bannerTimer = 0;
          if (active()?.notice === notice) dispatch({type: "ui:dismiss", session_id: id});
        }, 4000);
      }
    }
    if (!notice) return;
    banner.dataset.kind = notice.type === "error" ? "provider" : "usage";
    if (byId("banner-title").textContent !== notice.text) setText("banner-title", notice.text);
    const reset = notice.resets_at == null ? null : dateOf(notice.resets_at);
    const copy = reset && !Number.isNaN(+reset)
      ? "Resets " + reset.toLocaleString(undefined, {weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit"})
      : "";
    if (byId("banner-copy").textContent !== copy) setText("banner-copy", copy);
  }

  function renderPermission(next, result, queue = [], page = 0) {
    const card = byId("permission");
    card.hidden = !next;
    const pager = byId("permission-pager");
    pager.hidden = queue.length < 2;
    if (queue.length > 1) {
      setText("permission-page", (page + 1) + " of " + queue.length);
      byId("permission-prev").disabled = page === 0 || Boolean(actionPending("permission"));
      byId("permission-next").disabled = page === queue.length - 1 || Boolean(actionPending("permission"));
    }
    if (next !== permission) {
      permission = next;
      if (next) {
        setText("permission-heading", next.name + " needs permission");
        setText("permission-description", next.description ?? "");
        card.querySelector("pre").textContent = next.input?.command ?? next.input?.file_path ?? inputText(next.input);
        const suggestions = Boolean(next.suggestions?.length);
        card.querySelector('[data-permission="always"]').hidden = !suggestions;
        byId("permission-suggestion").hidden = !suggestions;
        byId("allow").focus();
      } else if (card.contains(document.activeElement) || document.activeElement === document.body) {
        if (!prompt.disabled && !document.querySelector("dialog:modal")) prompt.focus({preventScroll: true});
      }
    }
    for (const option of card.querySelectorAll("button")) option.disabled = Boolean(actionPending("permission"));
    // The answer shows as a small chip for a few seconds, then goes.
    const note = byId("permission-result");
    if (result !== shownResult) {
      shownResult = result;
      resultGone = false;
      clearTimeout(resultTimer);
      if (result) {
        const allowed = result.behavior === "allow";
        note.replaceChildren(icon(allowed ? "check" : "close", allowed ? "positive" : "error"),
          (allowed ? "Allowed " : "Denied ") + result.name);
        resultTimer = setTimeout(() => { resultGone = true; note.hidden = true; }, 4000);
      }
    }
    note.hidden = !result || resultGone;
  }

  function renderTodos(items) {
    if (items === lastTodos) return;
    lastTodos = items;
    byId("todo").hidden = !items?.length;
    if (!items?.length) return;
    let done = 0;
    const rows = items.map((task) => {
      const {content, status} = task;
      const complete = taskDone(task);
      const working = status === "in_progress";
      if (complete) done++;
      const li = element("li");
      li.dataset.state = complete ? "done" : working ? "active" : "pending";
      li.append(icon(complete ? "check" : working ? "clock" : "circle", complete ? "positive" : working ? "role-icon" : "muted"),
        element("span", "", content), element("span", "todo-state", complete ? "Done" : working ? "In progress" : "Pending"));
      return li;
    });
    setText("todo-count", done + " of " + items.length + " done");
    const progress = byId("todo-progress");
    progress.max = items.length;
    progress.value = done;
    byId("todo").querySelector("ul").replaceChildren(...rows);
  }

  // One card per run of identical calls (same tool, same input): it shows the last call's result and a ×N count.
  function cardsFor(calls) {
    const groups = [];
    for (const call of calls) {
      const tool = resolvedTool(call.block, call.info);
      const key = (tool.name ?? "") + JSON.stringify(tool.input ?? null);
      const last = groups.at(-1);
      if (last?.key === key) Object.assign(last, {info: call.info, block: call.block, repeat: last.repeat + 1});
      else groups.push({key, toolId: call.toolId, info: call.info, block: call.block, repeat: 1});
    }
    return groups.map(({toolId, info, block, repeat}) => cardFor(toolId, info, block, repeat));
  }

  // The line under the conversation while a run goes on: what runs now and for how long. It opens the task list.
  const live = byId("live");
  let liveChosen;
  let liveSince = null;
  live.querySelector("summary").addEventListener("click", (event) => {
    if (live.dataset.tasks === "false") event.preventDefault();
    else liveChosen = !live.open;
  });
  const shorten = (text, limit) => text.replace(/\s+/g, " ").trim().slice(0, limit);
  const toolLabel = ({name, input}) => /^(Bash|PowerShell)$/.test(name)
    ? "Running " + shorten(input?.command ?? "", 48)
    : name + " " + shorten((input?.file_path ?? input?.pattern ?? input?.description ?? "").split(/[\\/]/).pop(), 40);
  function renderLive(session) {
    const working = busy() || waiting();
    const background = Boolean(session?.backgroundTasks);
    const tasks = session?.todos ?? [];
    const hasOpenTasks = tasks.some((task) => !taskDone(task));
    renderTodos(hasOpenTasks ? tasks : undefined);
    live.dataset.tasks = String(hasOpenTasks);
    live.open = hasOpenTasks && (liveChosen ?? true);
    live.hidden = !working && !background && !hasOpenTasks;
    if (live.hidden) {
      liveSince = null;
      return;
    }
    const tool = [...(session?.tools?.values() ?? [])].findLast((entry) => entry.name && !entry.complete
      && entry.started >= (session.startedAt ?? 0));
    const finished = tasks.filter(taskDone).length;
    const rate = session?.speed ? ` · ${rateLabel(session.speed.tokens_per_s)}` : "";
    // FreeRouter names its source and model; other providers the model of the last response.
    const route = !working ? "" : session?.route ? ` · ${session.route.source} · ${session.route.model}${rate}`
      : session?.speed ? ` · ${session.speed.model}${rate}` : "";
    const label = (waiting() ? "Waiting for permission" : working ? (tool ? toolLabel(tool) : "Working")
      : background ? "Background work in progress" : `Tasks · ${finished} of ${tasks.length} done`) + route;
    if (byId("live-label").textContent !== label) setText("live-label", label);
    live.dataset.busy = String(working || background);
    liveSince = working ? (tool?.started ?? startedAt) : null;
    tickLive();
  }
  function tickLive() {
    setText("live-time", liveSince != null ? spoken((Date.now() - liveSince) / 1000) : "");
  }

  function cardFor(toolId, info, fallback, repeat = 1) {
    const cached = cards.get(toolId);
    if (cached && cached.info === info && cached.fallback === fallback && cached.repeat === repeat) return cached.node;
    const id = cached?.id ?? "tool-" + ++messageIndex;
    const node = toolCard(resolvedTool(fallback, info), id, expanded.has(toolId), repeat);
    node.querySelector("button").addEventListener("click", (event) => {
      const open = !expanded.has(toolId);
      if (open) expanded.add(toolId);
      else expanded.delete(toolId);
      event.currentTarget.setAttribute("aria-expanded", String(open));
      node.querySelector(".card-body").hidden = !open;
    });
    const hadFocus = cached?.node.contains(document.activeElement);
    cards.set(toolId, {id, info, fallback, repeat, node});
    if (hadFocus) queueMicrotask(() => node.querySelector("button").focus({preventScroll: true}));
    return node;
  }

  // Buttons under a request or a reply: copy, fork, and for a reply pin and read aloud; for a request retry and edit.
  // Fork copies the whole conversation (Claude Code cannot fork at one message). Pins are kept in this browser.
  const pinKey = () => "bridge-pins:" + state.activeId;
  const pinned = () => { try { return new Set(JSON.parse(localStorage.getItem(pinKey()) ?? "[]")); } catch { return new Set(); } };
  const withoutAttachmentNote = (text) => String(text ?? "").replace(/(?:^|\n\n)\[Attached: [^\n]*\]$/, "");
  const textOf = (message) => {
    const hasAttachments = (message.blocks ?? []).some((block) => block?.type === "attachment");
    return (message.blocks ?? []).filter((block) => block?.type === "text")
      .map((block) => hasAttachments ? withoutAttachmentNote(block.text) : (block.text ?? "")).join("\n\n");
  };
  const filesOf = (message) => (message.blocks ?? []).filter((block) => block?.type === "attachment")
    .map((block) => block.data !== undefined ? {name: block.name, type: block.media_type, data: block.data}
      : {name: block.name, text: block.text ?? ""});
  // Retry and edit rewind the conversation, so they wait until the current run has stopped.
  const canRework = () => canSend(active()?.status) && !active()?.starting && !waiting();
  const ago = (seconds) => {
    if (seconds == null) return "";
    const gap = Date.now() / 1000 - seconds;
    return gap < 60 ? "Just now" : gap < 3600 ? Math.floor(gap / 60) + " min ago" : clock(seconds);
  };
  function actionButton(name, label, onClick, pressed, disabled = false) {
    const button = element("button", "icon-button msg-action");
    button.type = "button";
    button.title = label;
    button.setAttribute("aria-label", label);
    if (pressed !== undefined) button.setAttribute("aria-pressed", String(pressed));
    button.disabled = Boolean(disabled);
    button.append(icon(name));
    button.addEventListener("click", () => { if (["retry", "edit", "steer", "close"].includes(name)) pressOnly(button); onClick(button); });
    return button;
  }
  function messageActions(message, role, text = textOf(message)) {
    const bar = element("div", "msg-actions row");
    const copy = actionButton("copy", "Copy", (button) => copyWithFeedback(button, () => text));
    const fork = actionButton("fork", "Fork conversation", (button) => press(button, async () => {
      const meta = active()?.meta;
      if (!meta?.claude_session_id) throw new Error("Send a message first");
      await actions.createSession({resume: meta.claude_session_id, fork: true, cwd: meta.cwd, provider: meta.provider,
        model: meta.model, effort: meta.effort, permission_mode: meta.permission_mode});
    }, {lazy: true, tip: "Forked"}));
    const time = element("span", "small muted msg-time", ago(message.sent_at ?? message.done?.finished_at));
    if (role === "user") {
      const rework = canRework();
      const retry = actionButton("retry", "Retry from here", async () => {
        if (!canRework()) return;
        const id = state.activeId;
        // Put the text in the box at once; the server rewind runs behind it.
        const before = {text: prompt.value, files: attachments.get(id)};
        const files = filesOf(message);
        const fill = (value, list) => {
          prompt.value = value;
          resetPromptHistory();
          if (list?.length) attachments.set(id, list); else attachments.delete(id);
          renderTiles();
          syncComposer();
          persistDraft(id, prompt.value);
        };
        fill(text, files);
        prompt.focus();
        let rewound;
        const ok = await runAction("retry", async () => {
          rewound = await actions.retry(message.message_id);
        });
        if (state.activeId !== id) return;
        if (!ok || !rewound) {
          // The server may have rewound before the answer failed: then the request is gone, so keep its text in the box.
          const stillShown = active()?.messages?.some((item) => item.message_id === message.message_id);
          if (stillShown) fill(before.text, before.files);
          return;
        }
        if (rewound.text !== undefined && rewound.text !== text && prompt.value === text) fill(rewound.text, files);
      }, undefined, !rework);
      const edit = actionButton("edit", "Edit message", () => {
        if (!canRework()) return;
        editing = {messageId: message.message_id, text};
        scheduleRender();
      }, undefined, !rework);
      bar.append(time, message.steered ? "" : retry, message.steered ? "" : edit, copy, fork);
    } else {
      const id = message.message_id;
      const pin = actionButton("pin", "Pin", (button) => {
        const set = pinned();
        if (set.has(id)) set.delete(id); else set.add(id);
        localStorage.setItem(pinKey(), JSON.stringify([...set]));
        button.setAttribute("aria-pressed", String(set.has(id)));
      }, pinned().has(id));
      const speak = actionButton("speaker", "Read aloud", (button) => {
        if (!("speechSynthesis" in window)) return;
        if (speechSynthesis.speaking) { speechSynthesis.cancel(); return; }
        const utterance = new SpeechSynthesisUtterance(text.replace(/[`*#>_]/g, ""));
        utterance.onstart = () => button.setAttribute("aria-pressed", "true");
        utterance.onend = utterance.onerror = () => button.setAttribute("aria-pressed", "false");
        speechSynthesis.speak(utterance);
      }, false);
      bar.append(copy, fork, pin, speak, time);
    }
    return bar;
  }

  // Direct editor inside a request: Resend rewinds and sends the edited text in its place, Cancel leaves it as it was.
  function messageEditor(message) {
    const form = element("form", "message-edit");
    const input = element("textarea");
    input.value = editing.text;
    input.rows = 2;
    input.setAttribute("aria-label", "Edit message");
    const row = element("div", "message-edit-actions row");
    const resend = element("button", "primary", "Resend");
    resend.type = "submit";
    const cancel = element("button", "secondary", "Cancel");
    cancel.type = "button";
    const sync = () => { resend.disabled = !input.value.trim() || !canRework(); };
    const close = () => { editing = null; scheduleRender(); };
    input.addEventListener("input", () => { editing.text = input.value; sync(); });
    input.addEventListener("keydown", (event) => {
      if (event.isComposing || event.keyCode === 229) return;
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        if (!resend.disabled) form.requestSubmit();
      } else if (event.key === "Escape") {
        event.preventDefault();
        close();
      }
    });
    cancel.addEventListener("click", close);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const text = input.value.trim();
      if (!text || !canRework()) return;
      editing.text = input.value;
      const files = filesOf(message);
      const ok = await runAction("edit", async () => {
        const done = await actions.edit(message.message_id, text, files);
        if (!done) throw new Error("Stop the current response before editing a message.");
      });
      if (ok) close();
    });
    row.append(cancel, resend);
    form.append(input, row);
    sync();
    return form;
  }

  // Of a finished turn, everything but your request and the closing reply (thinking, short notes, tool calls and the
  // closing reply's own thinking and calls) goes into one fold named after its tool calls, closed by default. A turn that
  // still runs shows everything as it happens.
  function wrapProcess(nodes, closers) {
    const out = [];
    let segment = [];
    const flush = (last) => {
      const at = segment.findLastIndex((node) => closers.has(node));
      if (at < 0 || (last && !canSend(active()?.status))) { out.push(...segment); segment = []; return; }
      const closer = segment[at];
      const owner = closers.get(closer);
      const own = [...(owner?.thinking ?? []), ...(owner?.slots.map(({slot}) => slot) ?? [])];
      // Generated files are turn outputs, not process details. Keep the same players outside closed folds.
      const previews = segment.filter((node) => node.classList.contains("media-card"));
      const body = [...segment.filter((node, index) => index !== at && !node.classList.contains("media-card")), ...own];
      const filled = body.filter((node) => !node.classList.contains("activity") || node.childElementCount);
      // A lone tool fold already is one line; wrapping it would show the same summary twice.
      if (filled.length === 1 && filled[0].classList.contains("activity-group")) out.push(filled[0]);
      else if (filled.length) {
        const fold = foldFor("process:" + owner.message.message_id);
        syncChildren(fold.body, body);
        fold.body.removeAttribute("aria-label");
        const label = runSummary([...fold.body.querySelectorAll("[data-tool]")]
          .flatMap((card) => Array(Number(card.dataset.repeat)).fill(card.dataset.tool)));
        if (fold.summary.textContent !== label) fold.summary.textContent = label;
        fold.node.classList.add("process");
        fold.node.open = fold.chosen ?? false;
        out.push(fold.node);
      }
      out.push(...previews, closer);
      segment = [];
    };
    for (const node of nodes) {
      if (node.classList.contains("user")) { flush(false); out.push(node); } else segment.push(node);
    }
    flush(true);
    return out;
  }

  function renderHistory(session) {
    const rework = canRework();
    const inputs = [session, session?.historyRevision, session?.status, state.providers,
      editing?.messageId ?? null, rework];
    if (lastHistory && inputs.every((value, index) => value === lastHistory[index])) return;
    lastHistory = inputs;
    const entries = session?.messages ?? [];
    const used = new Set();
    const streamingTail = entries.findLast((message) => message.role === "assistant");
    const nodes = [];
    const firstDate = session?.displayDate;
    if (firstDate) {
      let dateRow = history.querySelector(".thread-date");
      if (!dateRow) {
        dateRow = element("div", "thread-date");
        dateRow.append(element("time", "", firstDate));
      }
      nodes.push(dateRow);
    }
    const working = [];
    const lastUserIndex = entries.findLastIndex((entry) => entry.role === "user");
    const closers = new Map(); // closing reply nodes and their rendered blocks
    const toolFlags = entries.map(toolOnly);
    const finalFlags = new Uint8Array(entries.length);
    let laterReply = false;
    for (let index = entries.length - 1; index >= 0; index--) {
      if (entries[index].role !== "assistant") laterReply = false;
      finalFlags[index] = !laterReply;
      laterReply = entries[index].role === "assistant" && (laterReply || !toolFlags[index]);
    }
    let shownName = false;
    let run;
    // Group consecutive tool calls and reveal the active group until the user chooses a state.
    let lastFlush; // the last fold written to nodes: its run, where it sits and how many nodes it took
    const paintFold = (target) => {
      const fold = foldFor(target.key);
      // Thinking that comes with a call sits in the fold, before that message's calls. The newest thinking (live or
      // last) stays out of it, below the fold, so the latest thing is always at the bottom.
      const latest = target.parts.length ? target.parts[target.parts.length - 1].thinking : [];
      syncChildren(fold.body, target.parts.flatMap(({thinking, calls}, index) =>
        [...(index === target.parts.length - 1 ? [] : thinking), ...cardsFor(calls)]));
      const label = runSummary(target.calls.map(({info, block}) => info?.name ?? block?.name));
      if (fold.summary.textContent !== label) fold.summary.textContent = label;
      fold.node.open = fold.chosen ?? (busy() && target.calls.some(({info}) => info && !info.complete));
      return [fold.node, ...previewsFor(target.calls), ...latest];
    };
    const flushRun = () => {
      if (!run) return;
      const group = paintFold(run);
      lastFlush = {run, at: nodes.length, count: group.length};
      nodes.push(...group);
      run = undefined;
    };
    for (const [index, message] of entries.entries()) {
      const {message_id: id, blocks = [], role} = message;
      const tools = toolFlags[index];
      // The name shows once per run of replies (tool-only messages show no name): again only after the user spoke.
      if (entries[index - 1]?.role !== role) shownName = false;
      let named = !tools && !shownName;
      if (!tools) shownName = true;
      const caret = busy() && message === streamingTail && message.partial;
      const editingThis = editing?.messageId === id;
      // One set of buttons per turn: under a request, and under the last reply before the next request.
      const final = Boolean(finalFlags[index]);
      // The closing reply stays visible when run details collapse.
      const closing = role === "assistant" && final && !tools && (index < lastUserIndex || canSend(active()?.status)) && textOf(message).trim() !== "";
      if (closing) named = true;
      let cached = messages.get(id);
      if (cached?.message !== message || cached.caret !== caret || cached.named !== named || cached.final !== final
          || cached.editing !== editingThis || cached.rework !== rework) {
        const previous = cached?.node;
        const wasOpen = cached?.thinking?.[0]?.open;
        // The article and its thinking blocks live on while text streams in, so hover and clicks are not lost.
        const node = previous ?? element("article");
        const focused = previous?.contains(document.activeElement) && document.activeElement.matches(messageFocusSelector)
          ? [...previous.querySelectorAll(messageFocusSelector)].indexOf(document.activeElement) : -1;
        node.className = role === "user" ? "message user" : "message assistant";
        const parts = [];
        const thoughts = [];
        if (named) {
          const heading = element("div", "message-heading");
          heading.append(role === "user" ? "You" : "ClaudeBridge");
          const sent = message.display_time ?? (message.sent_at == null ? "" : clock(message.sent_at));
          if (sent) heading.append(element("time", "small muted", sent));
          parts.push(heading);
        } else node.classList.add(tools ? "tools-only" : "continued");
        const slots = [];
        const hasAttachments = blocks.some((block) => block?.type === "attachment");
        const attachmentRow = element("div", "message-attachments row wrap");
        let toolGroup;
        for (const block of blocks) {
          if (!block) continue;
          if (block.type !== "tool_use") toolGroup = undefined;
          if (block.type === "thinking") {
            const kept = cached?.thinking?.[thoughts.length];
            const thinking = kept ?? element("details", "thinking-block");
            if (kept) kept.querySelector("p").textContent = block.thinking ?? block.text;
            else {
              thinking.open = wasOpen ?? false;
              thinking.append(element("summary", "", "Thinking"), element("p", "", block.thinking ?? block.text));
            }
            thoughts.push(thinking);
            parts.push(thinking);
          } else if (block.type === "tool_use") {
            if (!toolGroup) {
              const slot = element("div", "activity");
              slot.setAttribute("aria-label", "Tool calls and file changes");
              parts.push(slot);
              toolGroup = {slot, blocks: []};
              slots.push(toolGroup);
            }
            toolGroup.blocks.push(block);
          } else if (block.type === "text") {
            if (editingThis) continue;
            const body = markdownBlock(hasAttachments ? withoutAttachmentNote(block.text) : (block.text ?? ""), state.activeId);
            if (body.firstElementChild) parts.push(body);
          } else if (block.type === "attachment") {
            attachmentRow.append(attachmentTile(block));
          }
        }
        if (editingThis) {
          const editor = messageEditor(message);
          parts.push(editor);
          if (!cached?.editing) queueMicrotask(() => {
            if (editing?.messageId !== id) return;
            const input = editor.querySelector("textarea");
            input.focus({preventScroll: true});
            input.setSelectionRange(input.value.length, input.value.length);
          });
        }
        if (attachmentRow.children.length) parts.push(attachmentRow);
        if (message.done && !caret) {
          const {duration_s: duration, finished_at: finished, provider, model, worked, speeds} = message.done;
          const withRate = (name, rate) => rate ? `${name} ${rateLabel(rate)}` : name;
          // FreeRouter: every source and model that answered during the turn, in the order they first answered.
          const via = Array.isArray(worked) && worked.length
            ? "via " + worked.map((each) => withRate(`${each.source} · ${each.model}`, each.tokens_per_s)).join(", ")
            : !Array.isArray(speeds) || !speeds.length ? ""
            : speeds.length === 1 ? rateLabel(speeds[0].tokens_per_s)
            : speeds.map((each) => withRate(each.model, each.tokens_per_s)).join(", ");
          const summary = ["Replied in " + spoken(duration), clock(finished),
            [labelProvider(provider), modelLabel(state.providers, provider, model), via].filter(Boolean).join(" · ")];
          parts.push(element("p", "turn-done small muted", summary.filter(Boolean).join(" · ")));
        }
        if (!editingThis && final && !caret && !message.partial && !(role === "assistant" && busy() && message === streamingTail)) {
          let turn = textOf(message);
          if (role === "assistant") {
            const texts = [];
            for (let back = index; back >= 0 && entries[back].role === "assistant"; back--) texts.unshift(textOf(entries[back]));
            turn = texts.filter(Boolean).join("\n\n");
          }
          parts.push(messageActions(message, role, turn));
        }
        // A tool-only article is never shown: its thinking sits in or below the fold and must stay there.
        if (!tools) syncChildren(node, parts);
        if (caret) {
          const mark = element("span", "caret");
          mark.setAttribute("aria-hidden", "true");
          const body = node.lastElementChild;
          const tail = body?.classList.contains("message-markdown") ? body.lastElementChild : body;
          if (tail?.tagName === "P") tail.append(mark);
          else node.append(mark);
        }
        if (focused >= 0) queueMicrotask(() => node.querySelectorAll(messageFocusSelector)[focused]?.focus({preventScroll: true}));
        cached = {message, caret, named, final, editing: editingThis, rework, node, slots, thinking: thoughts};
        messages.set(id, cached);
      }
      if (closing) closers.set(cached.node, cached);
      const runCalls = [];
      for (const {slot, blocks} of cached.slots) {
        const calls = [];
        for (const block of blocks) {
          const toolId = block.id ?? block.tool_use_id;
          if (toolId == null || used.has(toolId)) continue;
          used.add(toolId);
          calls.push({toolId, info: session.tools?.get(toolId), block});
        }
        runCalls.push(...calls);
        if (!tools) syncChildren(slot, cardsFor(calls));
      }
      if (tools) {
        run ??= {key: id, calls: [], parts: []};
        run.calls.push(...runCalls);
        run.parts.push({thinking: cached.thinking, calls: runCalls});
      } else {
        flushRun();
        nodes.push(cached.node, ...previewsFor(runCalls));
      }
    }
    for (const [id, info] of session?.tools ?? []) {
      if (!used.has(id) && info.name) working.push({toolId: id, info});
    }
    // Calls no message holds yet join the fold of the last tool run (or start one) instead of standing loose.
    // Calls that belong to no message (running now, or whose message was replaced) sit above the last reply, whether it
    // still streams or is the final answer, so a reply is never followed by tool calls.
    const lastEntry = entries[entries.length - 1];
    const lastReply = lastEntry?.role === "assistant" && !toolOnly(lastEntry) ? messages.get(lastEntry.message_id)?.node : undefined;
    // Right under a fold of the same turn, they join that fold: one block, not two.
    if (!run && working.length && lastFlush && lastReply && nodes[lastFlush.at + lastFlush.count] === lastReply) {
      lastFlush.run.calls.push(...working);
      lastFlush.run.parts.push({thinking: [], calls: working.splice(0)});
      nodes.splice(lastFlush.at, lastFlush.count, ...paintFold(lastFlush.run));
    }
    const streamingAt = !run && working.length ? nodes.indexOf(lastReply) : -1;
    if (working.length) {
      run ??= {key: "working", calls: [], parts: []};
      run.calls.push(...working);
      run.parts.push({thinking: [], calls: working});
    }
    const before = nodes.length;
    flushRun();
    if (streamingAt >= 0) nodes.splice(streamingAt, 0, ...nodes.splice(before));
    syncChildren(history, wrapProcess(nodes, closers));
    if (messages.size > entries.length) {
      const ids = new Set(entries.map((entry) => entry.message_id));
      for (const id of messages.keys()) if (!ids.has(id)) messages.delete(id);
    }
    const filled = Boolean(entries.length || working.length || waiting());
    const opening = !filled && Boolean(session ? session.loading : sessionLoading);
    byId("thread-loading").hidden = !opening;
    byId("new-history").hidden = filled || opening;
    byId("new-history").firstElementChild.textContent = session ? "Start by describing what to work on in this folder." : "Start a new session to begin.";
  }

  function syncChoices() {
    const meta = active()?.meta;
    const {providers} = state;
    const signature = JSON.stringify([state.activeId, meta?.provider, meta?.model, meta?.effort, meta?.permission_mode, providers]);
    const options = [
      ["provider", "provider", selectableProviders(providers).map(({id}) => id), (v) => v ? providerLabel(v, providers) : "Provider",
        (v) => "p-" + v],
      ["model", "model", providers.find(({id}) => id === meta?.provider)?.models ?? [],
        (v) => v ? modelLabel(providers, meta?.provider, v) : "Model", null, null, tierMark],
      ["effort", "effort", effortOptions, (v) => v ? titleCase(v) + " effort" : "Effort", null, (v) => String(effortOptions.indexOf(v) + 1)],
      ["mode", "permission_mode", Object.keys(modeLabels), (v) => modeLabels[v] ?? (v || "Permission mode"), (v) => "m-" + v]
    ];
    const folder = byId("folder-button");
    folder.disabled = !meta || waiting() || busy() || Boolean(active()?.starting || actionPending("patch"));
    setText("folder-label", meta?.cwd ? folderName(meta.cwd) : "No folder");
    folder.title = meta?.cwd ? "Change folder: " + meta.cwd : "Change folder";
    // The footer buttons of provider, effort and permission mode show only a mark or a number; the name is the tooltip and the screen-reader text.
    const mark = (name) => icon(document.getElementById("i-" + name) ? name : "plug");
    for (const [name, key, values, label, iconName, short, menuMark] of options) {
      const opener = byId(name + "-button");
      const menu = byId(name + "-menu");
      opener.disabled = !meta || waiting() || busy() || Boolean(active()?.starting || actionPending("patch"));
      if (opener.disabled && menu.matches(":popover-open")) menu.hidePopover();
      if (signature === lastChoices) continue;
      const text = label(meta?.[key]);
      if (iconName) {
        opener.firstElementChild.replaceChildren(mark(iconName(meta?.[key] ?? "")), element("span", "sr-only", text));
      } else if (short) {
        opener.firstElementChild.replaceChildren(element("span", "", meta?.[key] ? short(meta[key]) : "–"), element("span", "sr-only", text));
      } else opener.firstElementChild.textContent = text;
      opener.title = text;
      const current = meta?.[key];
      const row = key === "model" ? providers.find(({id}) => id === meta?.provider) : undefined;
      const listed = key !== "provider" && current && !values.includes(current) ? [...values, current] : values;
      const choices = key === "model" ? groupModels(row, listed) : listed;
      const unavailable = new Set(key === "model"
        ? providers.find(({id}) => id === meta?.provider)?.unavailable_models ?? []
        : key === "provider" ? providers.filter(({usable}) => usable === false).map(({id}) => id) : []);
      menuContent(menu).replaceChildren(...choices.flatMap((value, index) => {
        const option = element("button", "", `${short ? short(value) + " · " : ""}${label(value)}${unavailable.has(value) ? " (Unavailable)" : ""}`);
        option.type = "button";
        if (iconName || menuMark) option.prepend(mark((iconName ?? menuMark)(value)));
        option.setAttribute("aria-pressed", String(value === meta?.[key]));
        option.disabled = unavailable.has(value) && value !== meta?.[key];
        option.addEventListener("click", async () => {
          menu.hidePopover();
          opener.focus();
          if (value === meta?.[key]) return;
          await runAction("patch", async (id) => {
            const session = await api.patchSession(id, {[key]: value});
            dispatch({type: "ui:session", session});
          });
          if (document.activeElement === document.body && !opener.disabled) opener.focus();
        });
        // A gap between provider groups; the menu then flips with its items, so the gap stays between the same two.
        const gap = index && (key === "provider" ? providerGroup(value) !== providerGroup(choices[index - 1])
          : key === "model" && modelGroup(row, value) !== modelGroup(row, choices[index - 1]));
        return gap ? [element("hr"), option] : [option];
      }));
    }
    lastChoices = signature;
  }

  function syncRows() {
    if (panel.hidden || sessions.hidden) return;
    const query = byId("session-search").value.trim().toLowerCase();
    const signature = JSON.stringify([state.sessions, state.providers, state.activeId, sessionLoading, initialError, query, [...collapsed], folderOrder, [...pickedSessions]]);
    if (signature === lastRows) return;
    lastRows = signature;
    const rows = byId("session-rows");
    const activeRowId = document.activeElement?.dataset.session;
    const shown = state.sessions.filter((session) => !query
      || [session.title, session.cwd, labelProvider(session.provider)].some((text) => text?.toLowerCase().includes(query)));
    matchingSessionIds = new Set(shown.map(({id}) => id));
    if (!matchingSessionIds.has(sessionSelectionAnchor)) sessionSelectionAnchor = undefined;
    for (const id of pickedSessions) {
      if (!matchingSessionIds.has(id)) pickedSessions.delete(id);
    }
    const selecting = pickedSessions.size > 0;
    byId("sessions-select-all").disabled = !matchingSessionIds.size;
    byId("sessions-clear").hidden = byId("sessions-delete").hidden = !selecting;
    const groups = groupByFolder(shown);
    const nodes = [];
    for (const cwd of arranged(groups.keys(), folderOrder, (folder) => folder)) {
      const items = groups.get(cwd);
      // Keep all matching rows reachable while searching or selecting.
      const shut = groups.size > 1 && !query && !selecting && collapsed.has(cwd);
      if (groups.size > 1) nodes.push(groupHeader(cwd, items.length, shut, "tab-group row-group"));
      if (!shut) nodes.push(...items.map(sessionRow));
    }
    replaceReordered(rows, nodes, animateFolders);
    animateFolders = false;
    if (activeRowId) {
      const next = [...rows.querySelectorAll("[data-session]")].find((row) => row.dataset.session === activeRowId);
      (next ?? byId("session-search")).focus();
    }
    const empty = byId("sessions-empty");
    empty.hidden = shown.length > 0;
    empty.toggleAttribute("data-loading", sessionLoading);
    empty.textContent = sessionLoading ? "Loading sessions…" : initialError || (query ? "No matching sessions." : "No sessions yet.");
  }

  function sessionRow(session) {
    const row = byId("session-row").content.firstElementChild.cloneNode(true);
    row.dataset.session = session.id;
    row.dataset.positionKey = "session:" + session.id;
    row.dataset.dropId = session.cwd;
    row.querySelector("[data-title]").textContent = session.title || "New session";
    row.querySelector("[data-provider]").textContent = labelProvider(session.provider) ?? "—";
    row.querySelector("[data-folder]").textContent = session.cwd ?? "";
    row.querySelector("[data-state]").textContent = stateLabels[session.state] ?? session.state ?? "Idle";
    row.querySelector("[data-activity]").textContent = session.display_activity
      ?? (session.last_activity == null ? "—" : dateOf(session.last_activity).toLocaleString());
    if (session.id === state.activeId) row.setAttribute("aria-current", "true");
    if (pickedSessions.size) row.setAttribute("aria-pressed", String(pickedSessions.has(session.id)));
    row.querySelector(".session-picked").toggleAttribute("hidden", !pickedSessions.has(session.id));
    row.querySelector(".dot").classList.add(session.state === "error" ? "fail"
      : session.state === "idle" ? "ok" : session.state === "stopped" ? "stopped" : "running");
    row.addEventListener("click", (event) => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || pickedSessions.size) {
        const ids = [...byId("session-rows").querySelectorAll(".session-row")].map(({dataset}) => dataset.session);
        sessionSelectionAnchor = pickListItem(pickedSessions, ids, session.id, sessionSelectionAnchor, event);
        syncRows();
        return;
      }
      actions.select(session.id);
      if (sheet.open) showPanel(false);
    });
    return row;
  }

  // The new-session form is one element: a dialog while sessions exist, the welcome screen while none do.
  const welcome = byId("welcome");
  let welcomeShown = false;
  let firstSync = true;
  let holdWelcome = false; // while a session opens from the welcome card, the card stays (switched off) until it is loaded
  function syncWelcome() {
    if (holdWelcome) return;
    const empty = !sessionLoading && !state.sessions.length && !initialError;
    // The first paint is the only swap without the effect: once the sessions have loaded, even a no-change sync ends it,
    // so closing the last session of a freshly opened page still plays the transition.
    if (empty === welcomeShown) { if (!sessionLoading) firstSync = false; return; }
    welcomeShown = empty;
    const swap = () => {
      welcome.querySelector(".welcome-card").style.animation = "";
      welcome.hidden = !empty;
      workspace.hidden = empty;
      document.querySelector(".topbar").hidden = empty;
      if (empty) {
        if (newDialog.open) newDialog.close();
        byId("welcome-form").append(form);
        openNew();
      } else {
        newDialog.append(form);
      }
    };
    // CRT switch-off of the old screen, switch-on of the new one (see "view transition" in style.css); none on first paint.
    // The names that animate each part exist only while the transition runs: a permanent name makes the part its own
    // layer, which made hover and clicks in the chat flicker.
    if (document.startViewTransition && !document.hidden && !firstSync) {
      document.documentElement.classList.add("vt");
      const transition = document.startViewTransition(swap);
      transition.finished.finally(() => document.documentElement.classList.remove("vt"));
    }
    else swap();
    firstSync = false;
  }

  // Tab order and visual groups belong to this browser. Session folders still come from the bridge.
  let lastTabs = "";
  const tabList = byId("tab-list");
  let hoveredTab = null;

  function indicatorTab() {
    if (hoveredTab?.isConnected) return hoveredTab;
    const focused = document.activeElement;
    if (focused && tabList.contains(focused) && focused.matches(":focus-visible")) {
      const focusedTab = focused.closest(".tab");
      if (focusedTab) return focusedTab;
    }
    return tabList.querySelector(".tab[data-active]");
  }

  function placeTabIndicator() {
    const tab = indicatorTab();
    if (!tab) {
      tabList.style.setProperty("--tab-indicator-opacity", "0");
      return;
    }
    const list = tabList.getBoundingClientRect();
    const rect = tab.getBoundingClientRect();
    tabList.style.setProperty("--tab-indicator-x", `${rect.left - list.left + tabList.scrollLeft}px`);
    tabList.style.setProperty("--tab-indicator-y", `${rect.top - list.top + tabList.scrollTop}px`);
    tabList.style.setProperty("--tab-indicator-w", `${rect.width}px`);
    tabList.style.setProperty("--tab-indicator-h", `${rect.height}px`);
    tabList.style.setProperty("--tab-indicator-opacity", "1");
  }

  tabList.addEventListener("pointerover", (event) => {
    if (event.pointerType === "touch") return;
    const tab = event.target.closest(".tab");
    if (!tab || tab === hoveredTab) return;
    hoveredTab = tab;
    placeTabIndicator();
  });
  tabList.addEventListener("pointerleave", () => {
    if (hoveredTab === null) return;
    hoveredTab = null;
    placeTabIndicator();
  });
  tabList.addEventListener("focusin", placeTabIndicator);
  tabList.addEventListener("focusout", () => requestAnimationFrame(placeTabIndicator));
  const layoutKey = fake ? "bridge-demo-layout" : "bridge-ui-layout";
  let layout = {};
  try { layout = JSON.parse(localStorage.getItem(layoutKey) ?? "{}") ?? {}; } catch { /* use default order */ }
  let tabOrder = Array.isArray(layout.tabs) ? layout.tabs : [];
  let folderOrder = Array.isArray(layout.folders) ? layout.folders : [];
  const tabGroups = new Map(Object.entries(layout.groups ?? {}));
  let animateTabs = false;
  let animateFolders = false;
  const collapsed = new Set();
  try { for (const cwd of JSON.parse(localStorage.getItem("bridge-ui-collapsed") ?? "[]")) collapsed.add(cwd); } catch { /* none saved */ }
  const folderName = (cwd) => (cwd ?? "").split(/[\\/]/).filter(Boolean).pop() ?? "No folder";
  const groupByFolder = (list) => {
    const groups = new Map();
    for (const session of list) groups.set(session.cwd, [...(groups.get(session.cwd) ?? []), session]);
    return groups;
  };
  // The button that folds one folder's sessions, in the tab strip and in the session list.
  function groupHeader(cwd, count, shut, className) {
    const header = element("button", className);
    header.type = "button";
    header.draggable = true;
    header.dataset.dragId = header.dataset.dropId = cwd;
    header.dataset.positionKey = "folder:" + cwd;
    header.title = cwd ?? "";
    header.setAttribute("aria-expanded", String(!shut));
    header.setAttribute("aria-label", folderName(cwd) + ", " + count + " sessions");
    header.append(icon("chevron", "chevron"), element("span", "tab-group-name", folderName(cwd)), element("span", "tab-group-count", String(count)));
    header.addEventListener("click", () => toggleGroup(cwd));
    return header;
  }

  const activeKey = fake ? "bridge-demo-active" : "bridge-ui-active";
  function saveLayout() {
    try {
      localStorage.setItem(layoutKey, JSON.stringify({tabs: tabOrder, folders: folderOrder, groups: Object.fromEntries(tabGroups)}));
    } catch { /* private mode still keeps the layout in memory */ }
  }

  function moveFolder(source, target, position) {
    const order = arranged(groupByFolder(state.sessions).keys(), folderOrder, (cwd) => cwd);
    if (source === target || !order.includes(source) || !order.includes(target)) return;
    folderOrder = moveBefore(order, source, target, position === "after");
    saveLayout();
    animateFolders = true;
    syncRows();
  }
  bindReorder(byId("session-rows"), "y", moveFolder);

  function pruneGroups() {
    let changed = false;
    const live = state.sessions.length ? new Set(state.sessions.map(({id}) => id)) : null;
    const counts = new Map();
    for (const [id, group] of [...tabGroups]) {
      if (live && !live.has(id)) {
        tabGroups.delete(id);
        changed = true;
      } else counts.set(group, (counts.get(group) ?? 0) + 1);
    }
    for (const [id, group] of [...tabGroups]) {
      if ((counts.get(group) ?? 0) < 2) {
        tabGroups.delete(id);
        changed = true;
      }
    }
    return changed;
  }

  function tabItems() {
    const items = new Map();
    // state.sessions is newest first; tabs not yet placed by hand keep oldest-left, so a new tab lands on the right.
    for (const session of arranged([...state.sessions].reverse(), tabOrder, ({id}) => id)) {
      const group = tabGroups.get(session.id);
      const key = group ? "group:" + group : "tab:" + session.id;
      if (!items.has(key)) items.set(key, []);
      items.get(key).push(session);
    }
    return items;
  }

  function moveTab(source, target, position, ungroup = false) {
    const items = tabItems();
    const sourceId = source.slice(4);
    if (!target) {
      if (ungroup && source.startsWith("tab:")) {
        tabGroups.delete(sourceId);
        pruneGroups();
        saveLayout();
        animateTabs = true;
        syncTabs();
      }
      return;
    }
    const targetId = target.slice(4);
    const moving = source.startsWith("tab:") ? state.sessions.filter(({id}) => id === sourceId) : items.get(source);
    if (!moving?.length || source === target) return;
    const keys = [...items.keys()];
    const sourceKey = keys.find((key) => items.get(key).some(({id}) => id === moving[0].id));
    const targetKey = keys.find((key) => key === target || (target.startsWith("tab:") && items.get(key).some(({id}) => id === targetId)));
    if (!targetKey || source === targetKey) return;
    if (position === "merge" && target.startsWith("tab:")) {
      const group = tabGroups.get(targetId) ?? crypto.randomUUID();
      tabGroups.set(targetId, group);
      for (const {id} of moving) tabGroups.set(id, group);
    } else if (source.startsWith("tab:") && (ungroup || targetKey !== sourceKey)) {
      tabGroups.delete(sourceId);
    }
    const moved = new Set(moving.map(({id}) => id));
    const remaining = [...items.values()].flat().map(({id}) => id).filter((id) => !moved.has(id));
    const targetIds = items.get(targetKey).map(({id}) => id).filter((id) => !moved.has(id));
    const after = position !== "before";
    const anchor = position === "merge" || (targetKey === sourceKey && source.startsWith("tab:"))
      ? targetId : after ? targetIds.at(-1) : targetIds[0];
    const at = remaining.indexOf(anchor);
    if (at < 0) return;
    remaining.splice(at + Number(after), 0, ...moved);
    tabOrder = remaining;
    pruneGroups();
    animateTabs = true;
    saveLayout();
    syncTabs();
  }
  bindReorder(tabList, "x", moveTab);

  function toggleGroup(cwd) {
    if (!collapsed.delete(cwd)) collapsed.add(cwd);
    try { localStorage.setItem("bridge-ui-collapsed", JSON.stringify([...collapsed])); } catch { /* private mode */ }
    lastTabs = "";
    lastRows = "";
    syncTabs();
    syncRows();
  }

  function fitTabs() {
    delete tabList.dataset.compact;
    // Measure the tabs themselves: scrollWidth also counts the sliding indicator and tabs mid-animation,
    // which wrongly collapsed labels right after a tab was added or closed.
    const first = tabList.firstElementChild;
    const last = tabList.lastElementChild;
    const need = first ? last.offsetLeft + last.offsetWidth - first.offsetLeft : 0;
    if (need > tabList.clientWidth + 1) tabList.dataset.compact = "";
    tabList.querySelector("[data-active]")?.scrollIntoView({block: "nearest", inline: "nearest"});
    placeTabIndicator();
  }

  // What a tab asks of the user: a permission, a question, or a finished run nobody has looked at yet.
  const attentionLabels = {permission: "needs permission", question: "has a question", done: "finished"};
  const unread = new Set();
  const lastState = new Map();
  function attention(session) {
    if (session.state === "waiting_permission") {
      const name = state.byId[session.id]?.pendingPermission?.name;
      return name === "AskUserQuestion" || (!name && session.asking) ? "question" : "permission";
    }
    return unread.has(session.id) ? "done" : "";
  }
  const running = ["requesting", "streaming", "waiting_permission"];
  function trackFinished(list) {
    for (const session of list) {
      const {id} = session;
      const now = session.state === "idle" && session.background_tasks ? "background" : session.state;
      const before = lastState.get(id);
      if (id === state.activeId || now === "background") unread.delete(id);
      else if (now === "idle" && running.includes(before)) unread.add(id);
      if (before !== undefined) announce(session, now, before);
      lastState.set(id, now);
    }
  }

  // Desktop notifications for an approval, a question and a finished run, when the user is not looking at that session.
  const announced = new Map();
  let warnedBlocked = false;
  let audio;
  function beep() {
    try {
      audio ??= new AudioContext();
      const tone = audio.createOscillator();
      const gain = audio.createGain();
      tone.frequency.value = 880;
      gain.gain.value = 0.08;
      tone.connect(gain).connect(audio.destination);
      tone.start();
      tone.stop(audio.currentTime + 0.18);
    } catch { /* no audio */ }
  }
  const pageTitle = document.title;
  function markTitle(text) {
    document.title = "● " + text;
    const clear = () => { if (document.hasFocus()) { document.title = pageTitle; window.removeEventListener("focus", clear); } };
    window.addEventListener("focus", clear);
  }
  function announce(session, now, before) {
    let kind = "";
    let key = "";
    if (now === "waiting_permission") {
      kind = attention(session);
      key = kind + ":" + (state.byId[session.id]?.pendingPermission?.request_id ?? "");
    } else if (now === "idle" && running.includes(before)) {
      kind = "done";
      key = "done:" + Date.now();
    }
    if (!kind || announced.get(session.id) === key) return;
    announced.set(session.id, key);
    if (fake) return;
    if (session.id === state.activeId && document.hasFocus() && !document.hidden) return;
    const title = state.byId[session.id]?.meta.title ?? session.title ?? "ClaudeBridge";
    const body = {permission: "Needs your approval", question: "Has a question for you", done: "Finished"}[kind];
    if (!("Notification" in window) || Notification.permission !== "granted") {
      // No desktop notification allowed: a beep and the tab title still tell you.
      beep();
      markTitle(body + " · " + title);
      if (!warnedBlocked && "Notification" in window) {
        warnedBlocked = true;
        taskNote("Desktop notifications are off for this page. Allow them in the browser's site settings.", false);
      }
      return;
    }
    const note = new Notification(title, {
      body,
      tag: session.id + ":" + kind
    });
    note.addEventListener("click", () => {
      window.focus();
      actions.select(session.id);
      note.close();
    });
  }
  // Browsers only allow the permission prompt after a click or key press.
  if ("Notification" in window && Notification.permission === "default" && !fake) {
    const ask = () => Notification.requestPermission();
    document.addEventListener("pointerdown", ask, {once: true});
    document.addEventListener("keydown", ask, {once: true});
  }

  function tabFor(session) {
    const title = state.byId[session.id]?.meta.title ?? session.title ?? "New session";
    const tab = element("div", "tab");
    tab.dataset.positionKey = tab.dataset.dragId = tab.dataset.dropId = "tab:" + session.id;
    tab.dataset.session = session.id;
    tab.draggable = true;
    const current = session.id === state.activeId;
    if (current) tab.dataset.active = "true";
    const select = element("button", "tab-select");
    select.type = "button";
    select.title = title + (session.cwd ? " · " + session.cwd : "");
    select.setAttribute("aria-label", title);
    if (current) select.setAttribute("aria-current", "true");
    const badge = element("span", "tab-badge", (title.match(/[\p{L}\p{N}]/u)?.[0] ?? "•").toUpperCase());
    const mark = attention(session);
    if (mark) {
      badge.append(element("span", "dot " + mark));
      select.setAttribute("aria-label", title + ", " + attentionLabels[mark]);
    }
    select.append(badge, element("span", "tab-title", title));
    select.addEventListener("click", () => actions.select(session.id));
    const close = element("button", "icon-button tab-close");
    close.type = "button";
    close.setAttribute("aria-label", "Close session " + title);
    close.title = "Close session";
    close.append(icon("close"));
    close.addEventListener("click", () => {
      if (!current) actions.select(session.id);
      byId("action-end").click();
    });
    tab.append(select, close);
    return tab;
  }

  // Save the shown order and the focused tab, so a restart reopens the same strip (the server list order moves).
  function rememberTabs(items) {
    if (!state.sessions.length) return;
    const shown = [...items.values()].flat().map(({id}) => id);
    if (JSON.stringify(shown) !== JSON.stringify(tabOrder)) {
      tabOrder = shown;
      saveLayout();
    }
    if (state.activeId !== null) try { localStorage.setItem(activeKey, state.activeId); } catch { /* private mode */ }
  }

  function syncTabs() {
    const list = state.sessions;
    byId("tabs").hidden = !list.length;
    trackFinished(list);
    if (pruneGroups()) saveLayout();
    const items = tabItems();
    rememberTabs(items);
    const signature = JSON.stringify([[...items].map(([key, tabs]) => [key, tabs.map((session) =>
      [session.id, state.byId[session.id]?.meta.title ?? session.title, attention(session), session.cwd])]), state.activeId]);
    if (signature === lastTabs) return;
    lastTabs = signature;
    const focused = document.activeElement.closest(".tab")?.dataset.session;
    const nodes = [...items].map(([key, tabs]) => {
      if (!key.startsWith("group:")) return tabFor(tabs[0]);
      const group = element("div", "tab-stack");
      group.setAttribute("role", "group");
      group.setAttribute("aria-label", "Grouped tabs");
      group.dataset.positionKey = group.dataset.dropId = key;
      const handle = element("button", "tab-handle", "⠿");
      handle.type = "button";
      handle.title = "Move tab group";
      handle.setAttribute("aria-label", handle.title);
      handle.dataset.dragId = key;
      handle.draggable = true;
      handle.addEventListener("click", () => openContextMenu(handle));
      group.append(handle, ...tabs.map(tabFor));
      return group;
    });
    replaceReordered(tabList, nodes, animateTabs);
    animateTabs = false;
    if (focused) tabList.querySelector(`.tab[data-session="${CSS.escape(focused)}"] .tab-select`)?.focus({preventScroll: true});
    fitTabs();
  }
  new ResizeObserver(fitTabs).observe(tabList);

  const draftPrefix = fake ? "bridge-demo-draft:" : "bridge-draft:";
  function readDraft(id) {
    if (id == null) return "";
    try { return sessionStorage.getItem(draftPrefix + id) ?? ""; }
    catch { return ""; }
  }

  function persistDraft(id, text) {
    if (id == null) return;
    const value = [sendingDrafts.get(id), text].filter(Boolean).join("\n");
    try {
      if (value) sessionStorage.setItem(draftPrefix + id, value);
      else sessionStorage.removeItem(draftPrefix + id);
    } catch { /* The in-memory draft still works if storage is unavailable. */ }
  }

  function nearLatest() {
    return thread.scrollHeight - thread.clientHeight - thread.scrollTop < 80;
  }

  function syncJump() {
    jump.hidden = !active() || nearLatest();
  }

  thread.addEventListener("scroll", syncJump, {passive: true});
  new ResizeObserver(syncJump).observe(thread);
  jump.addEventListener("click", () => {
    thread.focus({preventScroll: true});
    thread.scrollTop = thread.scrollHeight;
    syncJump();
  });
  window.addEventListener("pagehide", () => persistDraft(currentId, prompt.value));

  const shortCount = (tokens) => tokens < 1000 ? `${tokens}` : `${(tokens / 1000).toFixed(tokens < 10_000 ? 1 : 0)}k`;
  const severityClass = (percent) => percent >= 90 ? " crit" : percent >= 70 ? " warn" : "";
  const resetSpan = (seconds) => {
    const minutes = Math.ceil(seconds / 60);
    const days = Math.floor(minutes / 1440);
    const hours = Math.floor(minutes / 60);
    return days > 0 ? `${days}d ${hours % 24}h` : hours > 0 ? `${hours}h ${minutes % 60}m` : `${minutes}m`;
  };
  let quotaWindows = [];
  let lastQuotaKey = "";
  async function refreshQuota() {
    try {
      const data = await api.getQuota?.();
      if (Array.isArray(data?.windows)) {
        quotaWindows = data.windows.filter((window) => typeof window?.used_percent === "number"
          && typeof window.window_minutes === "number"
          && (window.resets_at === null || typeof window.resets_at === "number"));
        scheduleRender();
      }
    } catch { /* keep the last reading */ }
  }
  function setMetric(node, percent, description, label, suffix = "") {
    node.hidden = false;
    node.className = "chat-metric" + (percent == null ? "" : severityClass(percent));
    const value = percent == null ? "—" : `${percent}%`;
    node.querySelector(".metric-value").textContent = value;
    node.querySelector(".ring-value").style.strokeDashoffset = String(100 - Math.max(0, Math.min(100, percent ?? 0)));
    node.setAttribute("aria-label", description);
    const details = node.querySelector(".metric-details");
    const text = `${label} ${value}${suffix}`;
    if (details.textContent === text) return;
    const letters = Array.from(text);
    details.replaceChildren(...letters.map((letter, index) => {
      const span = document.createElement("span");
      span.textContent = letter;
      span.style.setProperty("--enter-delay", `${index * 12}ms`);
      span.style.setProperty("--exit-delay", `${(letters.length - 1 - index) * 12}ms`);
      return span;
    }));
  }
  function setLimitMetric(node, window, name, label) {
    if (!window) {
      node.hidden = true;
      return;
    }
    const left = window.resets_at == null ? null : window.resets_at - Date.now() / 1000;
    const expired = left !== null && left <= 0;
    const percent = expired ? null : Math.round(window.used_percent);
    const reset = expired ? "reset" : left === null ? "" : resetSpan(left);
    const reading = expired ? "reset · no new reading" : `${percent}% used${reset ? ` · resets in ${reset}` : ""}`;
    setMetric(node, percent, `${name} limit · ${reading}`, label, reset ? ` · ${reset}` : "");
  }
  // One metric at a time takes the group: the pointer may wander over the others without switching (see .chat-metric in style.css).
  const metricsBox = document.querySelector(".chat-metrics");
  function focusMetric(node) {
    for (const other of metricsBox.querySelectorAll(".chat-metric[data-focus]")) other.removeAttribute("data-focus");
    if (!node || node.hidden) { delete metricsBox.dataset.focus; return; }
    const visible = [...metricsBox.querySelectorAll(".chat-metric")].filter((item) => !item.hidden);
    const text = node.querySelector(".metric-details").scrollWidth + 4 + node.offsetWidth;
    // Slide to the group's left edge, and further left when the text would not fit in the group.
    const shift = -(node.offsetLeft - visible[0].offsetLeft) - Math.max(0, text - metricsBox.clientWidth);
    node.style.setProperty("--shift", shift + "px");
    node.dataset.focus = "";
    metricsBox.dataset.focus = "";
  }
  metricsBox.addEventListener("pointerover", (event) => {
    if (event.pointerType === "touch" || metricsBox.dataset.focus !== undefined) return;
    focusMetric(event.target.closest(".chat-metric"));
  });
  metricsBox.addEventListener("pointerleave", () => {
    const keyed = metricsBox.querySelector(".chat-metric:focus-visible");
    focusMetric(keyed);
  });
  metricsBox.addEventListener("focusin", (event) => {
    if (event.target.matches(":focus-visible")) focusMetric(event.target.closest(".chat-metric"));
  });
  metricsBox.addEventListener("focusout", () => {
    requestAnimationFrame(() => { if (!metricsBox.matches(":hover") && !metricsBox.querySelector(".chat-metric:focus-visible")) focusMetric(null); });
  });
  function renderChatMetrics(session) {
    const context = session?.context;
    if (context?.window > 0) {
      const percent = Math.round(context.percent ?? 100 * context.used / context.window);
      setMetric(byId("chat-context"), percent,
        `Context: ${percent}% · ${shortCount(context.used)} / ${shortCount(context.window)} tokens`, "Ctx");
    } else {
      setMetric(byId("chat-context"), null, "Context: no reading yet", "Ctx");
    }
    const limits = session?.meta.provider === "codex" ? quotaWindows : [];
    setLimitMetric(byId("chat-limit-five"), limits.find((window) => window.window_minutes === 300), "5 hour", "5h");
    setLimitMetric(byId("chat-limit-weekly"), limits.find((window) => window.window_minutes === 10_080), "weekly", "7d");
  }

  function render() {
    const session = active();
    const changed = currentId !== state.activeId || currentSession !== session;
    const nearEnd = nearLatest();
    if (editing && !session?.messages.some((message) => message.message_id === editing.messageId)) editing = null;
    if (changed) {
      editing = null;
      stopRename();
      if (currentId != null && state.byId[currentId]) {
        drafts.set(currentId, {text: prompt.value, scroll: thread.scrollTop});
        persistDraft(currentId, prompt.value);
      }
      search.close();
      currentId = state.activeId;
      currentSession = session;
      const draft = drafts.get(currentId);
      prompt.value = draft?.text ?? readDraft(currentId);
      resetPromptHistory();
      renderTiles();
      permission = undefined;
      expanded.clear();
      messages.clear();
      folds.clear();
      lastHistory = undefined;
      cards.clear();
      mediaPreviews.clear();
      history.replaceChildren();
      if (slash.matches(":popover-open")) slash.hidePopover();
    }
    const chatName = byId("chat-name");
    chatName.textContent = session ? (session.meta?.title || session.title || "New session") : "";
    chatName.title = chatName.textContent;
    renderChatMetrics(session);
    if (!sessionLoading) loadSkills(session?.meta?.cwd ?? "");
    if (session?.meta.provider === "codex") {
      const key = `${session.id}:${session.usage?.finished_at ?? ""}`;
      if (key !== lastQuotaKey) {
        lastQuotaKey = key;
        refreshQuota();
      }
    }
    byId("share-button").disabled = !session;
    byId("chat-search-button").hidden = !session;
    byId("chat-rename").disabled = !session || Boolean(actionPending("patch"));
    byId("chat-save").disabled = Boolean(actionPending("patch"));
    byId("action-end").disabled = !session;
    syncComposer();
    setStatus();
    renderBanner();
    renderHistory(session);
    renderLive(session);
    syncPanel();
    syncChoices();
    syncRows();
    syncTabs();
    syncWelcome();
    if (changed) thread.scrollTop = drafts.get(currentId)?.scroll ?? thread.scrollHeight;
    else if (nearEnd && !search.hasMatch()) thread.scrollTop = thread.scrollHeight;
    renderPermission(session?.pendingPermission, session?.permissionResult, session?.permissionQueue, session?.permissionPage);
    syncJump();
  }

  function scheduleRender() {
    if (renderFrame) return;
    renderFrame = requestAnimationFrame(() => {
      renderFrame = 0;
      render();
    });
  }

  async function runAction(kind, operation, onError = alertFailure) {
    const id = state.activeId;
    if (id === null || actionPending(kind)) return false;
    if (!pending.has(id)) pending.set(id, new Set());
    const operations = pending.get(id);
    operations.add(kind);
    render();
    try {
      await operation(id);
      return true;
    } catch (error) {
      onError(error, id);
      return false;
    } finally {
      operations.delete(kind);
      if (!operations.size) pending.delete(id);
      render();
    }
  }

  function syncPanel() {
    const open = narrow.matches ? sheet.open : state.panelOpen;
    panel.hidden = !open;
    workspace.dataset.panel = String(open && !narrow.matches);
    panelButton.setAttribute("aria-expanded", String(open));
  }

  function savePanelPrefs() {
    try { localStorage.setItem(panelPrefsKey, JSON.stringify({open: state.panelOpen, mode: panelMode})); } catch { /* private mode */ }
  }

  function switchPanel(mode) {
    panelMode = mode;
    savePanelPrefs();
    byId("session-selection").hidden = mode !== "sessions";
    for (const tab of panelTabs) {
      const view = byId(tab.getAttribute("aria-controls"));
      const selected = view.id === mode;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
      view.hidden = !selected;
    }
    syncPanel();
    syncRows();
  }

  function showPanel(open, mode = panelMode) {
    if (open && (onMcp() || onProviders())) {
      location.hash = "";
      syncOverlay();
    }
    actions.setPanelOpen(open);
    savePanelPrefs();
    if (narrow.matches) {
      if (open && !sheet.open) {
        panel.hidden = false;
        sheet.showModal();
      } else if (!open && sheet.open) sheet.close();
    }
    if (open) {
      switchPanel(mode);
      byId(mode + "-tab").focus();
    } else syncPanel();
  }

  function syncLayout() {
    if (narrow.matches) {
      sheet.append(panel);
      if (state.panelOpen && !onMcp() && !onProviders()) showPanel(true);
    } else {
      if (sheet.open) sheet.close();
      workspace.prepend(panel);
    }
    syncPanel();
    scheduleRender();
    scheduleViewport();
  }

  function scheduleViewport() {
    if (viewportFrame) return;
    viewportFrame = requestAnimationFrame(() => {
      viewportFrame = 0;
      const viewport = window.visualViewport;
      const focused = document.activeElement?.matches("textarea, input:not([type=checkbox])");
      const root = document.documentElement;
      if (!focused && initialViewport - (viewport?.height ?? innerHeight) < 120) initialViewport = innerHeight;
      const keyboard = narrow.matches && focused && initialViewport - (viewport?.height ?? innerHeight) > 120
        && (viewport?.scale ?? 1) === 1;
      root.dataset.keyboard = String(Boolean(keyboard));
      if (keyboard) root.style.setProperty("--visual-height", Math.round(viewport?.height ?? innerHeight) + "px");
      else root.style.removeProperty("--visual-height");
      for (const menu of document.querySelectorAll(".menu:popover-open")) positionMenu(menu);
    });
  }

  const menuAnchors = {
    "add-menu": "add-button", "slash-menu": "composer",
    "provider-menu": "provider-button", "model-menu": "model-button", "effort-menu": "effort-button", "mode-menu": "mode-button"
  };
  const contextMenu = byId("context-menu");
  let contextAnchor;
  let contextPoint;

  // A menu opened while its dialog is still switching on was placed on a scaled box; place it again when that ends.
  document.addEventListener("animationend", (event) => {
    if (event.target.matches?.("dialog")) for (const menu of event.target.querySelectorAll(".menu:popover-open")) positionMenu(menu);
  });

  function positionMenu(menu) {
    const context = menu === contextMenu;
    const anchor = context ? contextAnchor : byId(menuAnchors[menu.id]);
    if (!anchor) return;
    const bounds = anchor.getBoundingClientRect();
    if (menu === slash || "fit" in menu.dataset) menu.style.width = anchor.offsetWidth + "px"; // layout width: a dialog still opening is scaled, which skews bounds
    const height = window.visualViewport?.height ?? innerHeight;
    const above = bounds.top - menu.offsetHeight - 6;
    const below = bounds.bottom + 6;
    // Below its button by default; above only when it does not fit below.
    const top = below + menu.offsetHeight <= height - 8 || above < 8 && height - below > bounds.top ? below : above;
    const left = context ? contextPoint?.x ?? bounds.left : bounds.left;
    const y = context ? contextPoint?.y ?? bounds.bottom : top;
    menu.style.left = Math.max(8, Math.min(left, innerWidth - menu.offsetWidth - 8)) + "px";
    menu.style.top = Math.max(8, Math.min(y, height - menu.offsetHeight - 8)) + "px";
    // The items animate from the button's side (rank 0 is next to the button); style.css reads these.
    const side = context || top === below ? "below" : "above";
    const items = [...menu.querySelectorAll("button")];
    const count = Math.min(items.length, 9);
    menu.dataset.side = side;
    menu.style.setProperty("--count", count);
    items.forEach((item, index) => item.style.setProperty("--rank", Math.min(side === "above" ? items.length - 1 - index : index, count - 1)));
    menu.dataset.placed = ""; // style.css keeps an open menu invisible until it has its place
  }

  function orderActions(keys, source, move) {
    const index = keys.indexOf(source);
    if (index < 0) return [];
    const before = keys[index - 1];
    const after = keys[index + 1];
    return [
      ...(before === undefined ? [] : [["Move earlier", () => move(source, before, "before")]]),
      ...(after === undefined ? [] : [["Move later", () => move(source, after, "after")]])
    ];
  }

  function openContextMenu(target, point) {
    const anchor = target.closest([
      ".tab-handle", ".tab", ".tab-stack", ".tab-list", ".tabs",
      ".chat-name-bar", ".row-group", ".session-row",
      ".tool-card", ".diff-card", ".message", "#prompt",
      ".tile", "#chat-search", "#permission", ".live", ".jump-latest",
      "#banner", ".status-band", ".footer-line", ".composer", ".waiting-list li",
      ".session-search-row", ".session-list", "#side-panel-tabs", ".side-panel-header", ".side-panel-footer",
      ".session-section", ".env-section", ".context-section", ".panel-accordion > summary", ".panel-accordion",
      ".mcp-row", "#mcp-page", ".connections-item", ".connections-card", "#providers-page",
      "#welcome", ".welcome-card",
      "dialog[open]", "#thread", "#history", ".dock", ".conversation", ".topbar",
      "#side-panel", ".menu", ".app", "input, textarea"
    ].join(", "));
    if (!anchor) return false;
    const copy = (text) => navigator.clipboard.writeText(text);
    const isEditable = (node) => !node.disabled && !node.readOnly;
    const go = (hash) => () => { location.hash = hash; };
    const panelView = (mode) => () => showPanel(true, mode);
    const searchSessions = () => {
      showPanel(true, "sessions");
      byId("session-search").focus();
    };
    let commands = [];
    if (anchor.matches(".tab, .session-row")) {
      const id = anchor.dataset.session;
      const tab = anchor.matches(".tab");
      commands = [["Open session", () => { actions.select(id); if (sheet.open) showPanel(false); }],
        ...(tab ? [["New tab", openNew]] : []),
        [tab ? "Rename tab" : "Rename session", () => { actions.select(id); byId("chat-rename").click(); }],
        [tab ? "Close tab" : "Close session", () => { actions.select(id); byId("action-end").click(); }]];
      if (tab) {
        const group = tabGroups.get(id);
        if (group) commands.push(["Remove from tab group", () => { tabGroups.delete(id); pruneGroups(); saveLayout(); animateTabs = true; syncTabs(); }]);
        else commands.push(...orderActions([...tabItems().keys()], "tab:" + id, moveTab));
      }
    } else if (anchor.matches(".tab-handle, .tab-stack")) {
      const key = anchor.matches(".tab-handle") ? anchor.dataset.dragId : anchor.dataset.dropId;
      commands = [...orderActions([...tabItems().keys()], key, moveTab), ["New tab", openNew]];
      if (key.startsWith("group:")) {
        const group = key.slice(6);
        commands.push(["Ungroup tabs", () => {
          for (const [id, value] of [...tabGroups]) if (value === group) tabGroups.delete(id);
          saveLayout();
          animateTabs = true;
          syncTabs();
        }]);
      }
    } else if (anchor.matches(".tab-list, .tabs")) {
      commands = [["New tab", openNew], ["Search this chat", () => byId("chat-search-button").click(), byId("chat-search-button").hidden],
        ["Show sessions", panelView("sessions")], ["Show activity", panelView("activity")]];
    } else if (anchor.matches(".chat-name-bar")) {
      commands = [["Rename chat", () => byId("chat-rename").click(), byId("chat-rename").disabled],
        ["New tab", openNew],
        ["Close tab", () => byId("action-end").click(), byId("action-end").disabled],
        ["Search this chat", () => byId("chat-search-button").click(), byId("chat-search-button").hidden]];
    } else if (anchor === prompt) {
      const {selectionStart: start, selectionEnd: end} = prompt;
      const id = state.activeId;
      const draft = editorText();
      const selected = promptClipboardText(draft.slice(start, end));
      const replaceSelection = (text, inputType) => {
        // Clipboard permission prompts can outlive the current draft or selection.
        if (!isEditable(prompt) || state.activeId !== id || currentId !== id || editorText() !== draft
          || prompt.selectionStart !== start || prompt.selectionEnd !== end) return;
        const insertion = start === end ? promptInsertionCaret(draft, start) : start;
        prompt.setRangeText(text, insertion, start === end ? insertion : end, "end");
        prompt.dispatchEvent(new InputEvent("input", {bubbles: true, inputType, data: text || null}));
      };
      commands = [
        ["Cut", async () => { await copy(selected); replaceSelection("", "deleteByCut"); }, !isEditable(prompt) || !selected],
        ["Copy", () => copy(selected), !selected],
        ["Paste", async () => {
          const text = await navigator.clipboard.readText();
          if (text) replaceSelection(text.replace(/\r\n?/g, "\n"), "insertFromPaste");
        }, !isEditable(prompt)],
        ["Select all", () => { prompt.focus(); prompt.select(); }]
      ];
    } else if (anchor.matches("input, textarea")) {
      const hasRange = typeof anchor.selectionStart === "number";
      const start = hasRange ? anchor.selectionStart : 0;
      const end = hasRange ? anchor.selectionEnd : 0;
      const selected = hasRange ? anchor.value.slice(start, end) : "";
      const insert = (text) => {
        if (!isEditable(anchor)) return;
        if (hasRange) anchor.setRangeText(text, start, end, "end");
        else anchor.value += text;
        anchor.dispatchEvent(new InputEvent("input", {bubbles: true, inputType: "insertFromPaste", data: text}));
      };
      commands = [
        ["Cut", async () => {
          await copy(selected);
          if (!hasRange || !isEditable(anchor)) return;
          anchor.setRangeText("", start, end, "start");
          anchor.dispatchEvent(new InputEvent("input", {bubbles: true, inputType: "deleteByCut"}));
        }, !hasRange || !isEditable(anchor) || !selected],
        ["Copy", () => copy(selected), !selected],
        ["Paste", async () => {
          const text = await navigator.clipboard.readText();
          if (text) insert(text);
        }, !isEditable(anchor)],
        ["Select all", () => { anchor.focus(); anchor.select?.(); }]
      ];
    } else if (anchor.matches(".tile")) {
      const preview = anchor.querySelector(".tile-preview");
      const remove = anchor.querySelector(".tile-remove");
      commands = [["Preview attachment", () => preview?.click(), !preview],
        ...(remove ? [["Remove attachment", () => remove.click()]] : [])];
    } else if (anchor.matches("#chat-search")) {
      commands = [["Previous match", () => byId("chat-match-previous").click(), byId("chat-match-previous").disabled],
        ["Next match", () => byId("chat-match-next").click(), byId("chat-match-next").disabled],
        ["Close search", () => byId("chat-search-close").click()]];
    } else if (anchor.matches("#permission")) {
      const command = anchor.querySelector("pre")?.textContent ?? "";
      commands = [["Allow", () => anchor.querySelector('[data-permission="allow"]')?.click()],
        ["Allow always", () => anchor.querySelector('[data-permission="always"]')?.click()],
        ["Deny", () => anchor.querySelector('[data-permission="deny"]')?.click()],
        ...(command ? [["Copy command", () => copy(command)]] : [])];
    } else if (anchor.matches(".live")) {
      const summary = anchor.querySelector(":scope > summary");
      commands = [[anchor.open ? "Collapse tasks" : "Expand tasks", () => summary?.click()],
        ["Analytics", () => openReport("analytics")]];
    } else if (anchor.matches(".jump-latest")) {
      commands = [["Jump to latest", () => anchor.click()]];
    } else if (anchor.matches("#banner")) {
      const title = byId("banner-title").textContent;
      const detail = byId("banner-copy").textContent;
      commands = [["Dismiss notice", () => byId("dismiss-banner").click()]];
      if (title) commands.push(["Copy notice", () => copy([title, detail].filter(Boolean).join(" "))]);
    } else if (anchor.matches(".status-band")) {
      commands = [["Toggle session details", () => byId("session-status-toggle").click()],
        ["Analytics", () => openReport("analytics")],
        ["Review", () => openReport("review")],
        ["Audit", () => openReport("audit")],
        ["Board", () => openReport("board")]];
    } else if (anchor.matches(".footer-line")) {
      commands = [["Provider options", () => byId("provider-button").click()],
        ["Model options", () => byId("model-button").click()],
        ["Effort options", () => byId("effort-button").click()],
        ["Permission mode options", () => byId("mode-button").click()]];
    } else if (anchor.matches(".composer")) {
      commands = [["Focus message", () => prompt.focus()],
        ["Attach file", () => byId("file-input").click()],
        ["Slash commands", () => showSlash()],
        ["Paste into message", async () => {
          const text = await navigator.clipboard.readText();
          if (!text || prompt.disabled) return;
          prompt.focus();
          prompt.setRangeText(toPromptText(text.replace(/\r\n?/g, "\n")), prompt.selectionStart, prompt.selectionEnd, "end");
          prompt.dispatchEvent(new InputEvent("input", {bubbles: true, inputType: "insertFromPaste", data: text}));
        }, prompt.disabled]];
    } else if (anchor.matches(".waiting-list li")) {
      for (const button of anchor.querySelectorAll("button")) {
        commands.push([button.getAttribute("aria-label") || button.title || "Action", () => button.click(), button.disabled]);
      }
      const text = anchor.querySelector(".waiting-text")?.textContent;
      if (text) commands.push(["Copy queued message", () => copy(text)]);
    } else if (anchor.matches(".tool-card, .diff-card")) {
      const toggle = anchor.querySelector(".card-toggle");
      const diff = [...anchor.querySelectorAll(".diff-row code")].map((line) => line.textContent).join("\n");
      const output = [...anchor.querySelectorAll(".card-body pre")].map((pre) => pre.textContent).join("\n\n");
      commands.push([toggle.getAttribute("aria-expanded") === "true" ? "Collapse tool call" : "Expand tool call", () => toggle.click()]);
      if (diff || output) commands.push([diff ? "Copy diff" : "Copy tool details", () => copy(diff || output)]);
    } else if (anchor.matches(".message")) {
      const selection = getSelection();
      if (selection?.toString() && anchor.contains(selection.anchorNode)) commands.push(["Copy selection", () => copy(selection.toString())]);
      for (const button of anchor.querySelectorAll(".msg-actions button")) {
        commands.push([button.getAttribute("aria-label"), () => button.click()]);
      }
      if (!commands.length) commands.push(["Copy message", () => copy(anchor.querySelector(".message-markdown")?.textContent ?? "")]);
    } else if (anchor.matches("#thread, #history")) {
      commands = [["Search this chat", () => byId("chat-search-button").click(), byId("chat-search-button").hidden],
        ["Jump to latest", () => byId("jump-latest").click(), byId("jump-latest").hidden],
        ["Collapse tool calls", () => { for (const toggle of document.querySelectorAll("#history .card-toggle[aria-expanded=true]")) toggle.click(); }],
        ["New tab", openNew]];
    } else if (anchor.matches(".dock")) {
      commands = [["Focus message", () => prompt.focus()],
        ["Search this chat", () => byId("chat-search-button").click(), byId("chat-search-button").hidden],
        ["Analytics", () => openReport("analytics")],
        ["New tab", openNew],
        ["Close tab", () => byId("action-end").click(), byId("action-end").disabled]];
    } else if (anchor.matches(".topbar")) {
      commands = [["New tab", openNew],
        ["Search this chat", () => byId("chat-search-button").click(), byId("chat-search-button").hidden],
        ["Show sessions", panelView("sessions")],
        ["Show activity", panelView("activity")],
        ["Settings", () => settings.open()]];
    } else if (anchor.matches(".side-panel-header, #side-panel-tabs")) {
      commands = [["Show sessions", panelView("sessions")], ["Show activity", panelView("activity")],
        ["New session", openNew], ["Search sessions", searchSessions], ["Close panel", () => showPanel(false)]];
    } else if (anchor.matches(".session-search-row, .session-list")) {
      const selectAll = byId("sessions-select-all");
      const clear = byId("sessions-clear");
      const remove = byId("sessions-delete");
      commands = [["New session", openNew], ["Search sessions", () => byId("session-search").focus()],
        ["Select all sessions", () => selectAll.click(), selectAll.disabled],
        ["Clear selection", () => clear.click(), clear.hidden],
        ["Delete selected sessions", () => remove.click(), remove.hidden]];
    } else if (anchor.matches(".side-panel-footer")) {
      commands = [["Update ClaudeBridge", () => document.querySelector(".side-panel-footer .update-bridge")?.click()],
        ["Restart bridge", () => document.querySelector(".side-panel-footer .restart-bridge")?.click()],
        ["Stop bridge", () => document.querySelector(".side-panel-footer .stop-bridge")?.click()],
        ["Show sessions", panelView("sessions")], ["Show activity", panelView("activity")]];
    } else if (anchor.matches(".session-section, .env-section, .context-section")) {
      const details = anchor.querySelector(".panel-accordion");
      const summary = details?.querySelector(":scope > summary");
      commands = details ? [[details.open ? "Collapse section" : "Expand section", () => summary?.click()]] : [];
      if (anchor.classList.contains("context-section")) commands.push(["Compact now", () => byId("compact-now").click()]);
      commands.push(["Show sessions", panelView("sessions")], ["Show activity", panelView("activity")]);
    } else if (anchor.matches(".panel-accordion > summary, .panel-accordion")) {
      const details = anchor.matches("details") ? anchor : anchor.closest("details");
      const summary = details?.querySelector(":scope > summary");
      if (details) commands = [[details.open ? "Collapse section" : "Expand section", () => summary?.click()]];
      if (details?.dataset.section === "context") commands.push(["Compact now", () => byId("compact-now").click()]);
    } else if (anchor.matches(".mcp-row")) {
      const input = anchor.querySelector('input[role="switch"]');
      if (input) commands.push([input.checked ? "Disable server" : "Enable server", () => input.click()]);
      commands.push(["Reload servers", () => mcp?.show()], ["Back to chat", go("")],
        ["Connections", go("#providers")], ["Settings", () => settings.open()]);
    } else if (anchor.matches("#mcp-page")) {
      commands = [["Reload servers", () => mcp?.show()], ["Back to chat", go("")],
        ["Connections", go("#providers")], ["Settings", () => settings.open()]];
    } else if (anchor.matches(".connections-item")) {
      commands = [["Open provider", () => anchor.click()], ["Reload connections", () => connections?.show()],
        ["Back to chat", go("")], ["MCP servers", go("#mcp")]];
    } else if (anchor.matches(".connections-card")) {
      commands = [...anchor.querySelectorAll("button")].filter((button) => !button.hidden).map((button) =>
        [button.textContent.trim() || button.getAttribute("aria-label") || "Action", () => button.click(), button.disabled]);
      commands.push(["Reload connections", () => connections?.show()], ["Back to chat", go("")]);
    } else if (anchor.matches("#providers-page")) {
      commands = [["Reload connections", () => connections?.show()], ["Back to chat", go("")],
        ["MCP servers", go("#mcp")], ["Settings", () => settings.open()]];
    } else if (anchor.matches("#welcome, .welcome-card")) {
      commands = [["Start session", () => byId("start-session").click(), byId("start-session").disabled],
        ["New session", () => document.querySelector('.mode-switch [data-mode="new"]')?.click()],
        ["Continue a conversation", () => document.querySelector('.mode-switch [data-mode="resume"]')?.click()],
        ["Settings", () => settings.open()], ["MCP servers", go("#mcp")], ["Connections", go("#providers")],
        ["Check for update", () => document.querySelector(".welcome .update-bridge")?.click()],
        ["Restart bridge", () => document.querySelector(".welcome .restart-bridge")?.click()],
        ["Stop bridge", () => document.querySelector(".welcome .stop-bridge")?.click()]];
    } else if (anchor.matches("dialog[open]")) {
      const submit = anchor.querySelector('button[type="submit"]');
      const cancel = anchor.querySelector("[data-close], [data-dismiss]");
      if (anchor.id === "attachment-preview") {
        commands = [["Download", () => byId("attachment-preview-download").click()],
          ["Close", () => anchor.querySelector('button[type="submit"]')?.click()]];
      } else if (anchor.id === "workflow-dialog") {
        const add = anchor.querySelector('form[data-add] button[type="submit"]');
        commands = [["Add task", () => add?.click(), add?.disabled], ["Close", () => cancel?.click()]];
      } else {
        if (cancel) commands.push(["Cancel", () => cancel.click(), cancel.disabled]);
        if (submit) {
          const label = anchor.id === "end-session" ? "Close session"
            : anchor.id === "confirm-action" ? submit.textContent.trim() || "Confirm" : "Save";
          commands.push([label, () => submit.click(), submit.disabled]);
        }
        if (!commands.length) {
          for (const button of anchor.querySelectorAll("button")) {
            commands.push([button.getAttribute("aria-label") || button.textContent.trim() || "Action", () => button.click(), button.disabled]);
          }
        }
      }
    } else if (anchor.matches(".row-group")) {
      const order = arranged(groupByFolder(state.sessions).keys(), folderOrder, (cwd) => cwd);
      commands = [...orderActions(order, anchor.dataset.dragId, moveFolder),
        ["Toggle folder", () => anchor.click()], ["New session", openNew]];
    } else if (anchor.matches("#side-panel")) {
      commands = [["Show sessions", panelView("sessions")], ["Show activity", panelView("activity")],
        ["New session", openNew], ["Search sessions", searchSessions], ["Close panel", () => showPanel(false)]];
    } else if (anchor.matches(".conversation")) {
      commands = [["Rename chat", () => byId("chat-rename").click(), byId("chat-rename").disabled],
        ["Search this chat", () => byId("chat-search-button").click(), byId("chat-search-button").hidden],
        ["New tab", openNew], ["Close tab", () => byId("action-end").click(), byId("action-end").disabled]];
    } else if (anchor.matches(".menu")) {
      commands = [["Close menu", () => anchor.hidePopover()]];
    } else {
      commands = [["New tab", openNew],
        ["Search this chat", () => byId("chat-search-button").click(), byId("chat-search-button").hidden],
        ["Show sessions", panelView("sessions")], ["Show activity", panelView("activity")],
        ["Settings", () => settings.open()], ["MCP servers", go("#mcp")], ["Connections", go("#providers")]];
    }
    const link = target.closest("a[href]");
    if (link) commands.unshift(["Open in browser", () => window.open(link.href, "_blank", "noopener,noreferrer")]);
    if (!commands.length) return false;
    if (contextMenu.matches(":popover-open")) contextMenu.hidePopover();
    contextAnchor = anchor.matches(".tab") ? anchor.querySelector(".tab-select")
      : anchor.matches(".tab-stack") ? anchor.querySelector(".tab-handle, .tab-select")
      : anchor.matches(".tab-list, .tabs") ? byId("tab-new")
      : anchor.matches(".chat-name-bar") ? (byId("chat-save").hidden ? byId("chat-rename") : byId("chat-save"))
      : anchor.matches(".composer") ? prompt : anchor;
    contextPoint = point;
    (anchor.closest("dialog[open]") ?? document.body).append(contextMenu);
    menuContent(contextMenu).replaceChildren(...commands.map(([label, run, disabled = false]) => {
      const button = element("button", "", label);
      button.type = "button";
      button.disabled = disabled;
      button.addEventListener("click", async () => {
        contextMenu.hidePopover();
        contextAnchor.focus({preventScroll: true});
        try { await run(); } catch (failure) { taskNote(failure.message, false); }
      });
      return button;
    }));
    contextMenu.showPopover({source: contextAnchor});
    positionMenu(contextMenu);
    contextMenu.querySelector("button:not(:disabled)")?.focus();
    return true;
  }
  document.addEventListener("contextmenu", (event) => {
    const point = event.clientX || event.clientY ? {x: event.clientX, y: event.clientY} : undefined;
    if (openContextMenu(event.target, point)) event.preventDefault();
  });
  document.addEventListener("keydown", (event) => {
    if ((event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) && openContextMenu(event.target)) event.preventDefault();
  });

  let skillsCwd = null;
  function addSkillCommands(skills) {
    let added = false;
    for (const skill of skills) {
      const name = typeof skill?.name === "string" ? skill.name : "";
      if (!/^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/.test(name)) continue;
      const command = "/" + name;
      if (commandButtons.some((option) => option.dataset.command === command)) continue;
      const button = element("button", "");
      button.type = "button";
      button.dataset.command = command;
      const label = typeof skill.description === "string" && skill.description ? skill.description : "Skill";
      button.append(element("span", "slash-name", command), element("span", "slash-desc muted", label));
      slashSkills.append(button);
      commandButtons.push(button);
      added = true;
    }
    if (!added) return;
    renderMirror();
    if (slash.matches(":popover-open")) showSlash(prompt.value.trimStart(), false);
  }
  async function loadSkills(cwd) {
    if (skillsCwd === cwd) return;
    skillsCwd = cwd;
    try {
      const skills = await api.listSkills?.(cwd);
      if (Array.isArray(skills)) addSkillCommands(skills);
    } catch { /* keep the built-in commands */ }
  }

  function setSlashActive(option) {
    if (slashActive === option) return;
    if (slashActive) slashActive.removeAttribute("data-active");
    slashActive = option ?? null;
    if (slashActive) slashActive.setAttribute("data-active", "");
    renderMirror();
  }

  function moveSlashActive(step) {
    const options = commandButtons.filter((option) => !option.hidden && !option.disabled);
    if (!options.length) return;
    const index = options.indexOf(slashActive);
    const next = options[index < 0 ? (step > 0 ? 0 : options.length - 1) : (index + step + options.length) % options.length];
    setSlashActive(next);
    next.focus();
  }

  function acceptSlashSuggestion() {
    const suggestion = slashSuggestion();
    if (!suggestion) return false;
    acceptingSlash = true;
    prompt.focus();
    prompt.setRangeText(suggestion.text, suggestion.start, suggestion.end, "end");
    prompt.dispatchEvent(new Event("input", {bubbles: true}));
    acceptingSlash = false;
    if (slash.matches(":popover-open")) slash.hidePopover();
    renderMirror();
    return true;
  }

  function showSlash(filter = "/", moveFocus = true) {
    if (prompt.disabled) return;
    for (const option of commandButtons) option.hidden = !option.dataset.command.toLowerCase().startsWith(filter.toLowerCase());
    let previous = false;
    for (const group of slash.querySelectorAll(".menu-group")) {
      const shown = Boolean(group.querySelector("button:not([hidden])"));
      group.hidden = !shown;
      group.classList.toggle("has-divider", shown && previous);
      previous ||= shown;
    }
    const first = commandButtons.find((option) => !option.hidden);
    if (!first) {
      setSlashActive(null);
      if (slash.matches(":popover-open")) slash.hidePopover();
      return;
    }
    if (!slash.matches(":popover-open")) slash.showPopover({source: prompt});
    setSlashActive(first);
    positionMenu(slash);
    if (moveFocus) first.focus();
  }

  async function sendText(value, queue = false) {
    const copy = value.trim();
    if (!copy || !active()) return;
    // A retry or an edit is still rewinding the conversation: keep the text in the box until it has finished.
    if (actionPending("retry") || actionPending("edit")) return;
    // Not ready for a new turn yet (starting, permission pending, another send on its way): join the running turn.
    const running = !canSend(active()?.status) || Boolean(active()?.starting) || Boolean(actionPending("send"));
    const id = state.activeId;
    if (active()?.notice?.text === "Resumed session.") dispatch({type: "ui:dismiss", session_id: id});
    if (slash.matches(":popover-open")) slash.hidePopover();
    const previous = prompt.value;
    sendingDrafts.set(id, previous || value);
    const sentFiles = attachments.get(id) ?? [];
    attachments.delete(id);
    renderTiles();
    prompt.value = "";
    resetPromptHistory();
    const success = await runAction(actionPending("send") ? "add" : "send", async () => {
      if (running) { await actions.add(copy, sentFiles, queue); return; }
      if (await actions.send(copy, sentFiles) === false) throw new Error("The message could not be sent yet. Try again.");
    });
    sendingDrafts.delete(id);
    if (!success) {
      const draft = state.activeId === id ? {text: prompt.value, scroll: thread.scrollTop} : drafts.get(id);
      const next = [previous || value, draft?.text].filter(Boolean).join("\n");
      if (state.activeId === id) {
        prompt.value = next;
      } else {
        drafts.set(id, {...draft, text: next});
      }
      attachments.set(id, [...sentFiles, ...(attachments.get(id) ?? [])]);
      renderTiles();
      syncComposer();
    }
    if (state.byId[id]) persistDraft(id, state.activeId === id ? prompt.value : drafts.get(id)?.text);
  }

  // "New session" asks for a folder; "Continue a conversation" picks one of the saved terminal conversations.
  function setMode(mode) {
    form.dataset.mode = mode;
    for (const button of form.querySelectorAll("[data-mode]")) button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
  }
  for (const button of form.querySelectorAll("button[data-mode]")) button.addEventListener("click", () => setMode(button.dataset.mode));

  // The saved conversations, newest first. Ctrl-click picks one at a time, Ctrl+Shift-click (or Shift-click) a range,
  // and the bar deletes the picked ones, or all of them, after one confirmation.
  const picked = new Set();
  let historyRows = [];
  let historySelectionAnchor;
  function syncPicked() {
    historyRows.forEach(({entry, item, row}) => {
      const on = picked.has(entry.id);
      item.toggleAttribute("data-selected", on);
      row.setAttribute("aria-pressed", String(on));
    });
    const count = picked.size;
    byId("cli-list").toggleAttribute("data-selecting", count > 0);
    byId("cli-bar").hidden = !historyRows.length;
    byId("cli-hint").textContent = count ? count + (count === 1 ? " conversation selected" : " conversations selected")
      : "Ctrl-click picks several, Ctrl+Shift-click a range.";
    byId("cli-all").textContent = count === historyRows.length ? "Select none" : "Select all";
    byId("cli-delete").hidden = !count;
    byId("cli-delete").textContent = "Delete " + count;
  }
  // The pressed conversation shows a spinner in place of its delete icon until its session is open.
  function setOpening(id) {
    byId("cli-list").toggleAttribute("data-opening", Boolean(id));
    for (const {entry, item} of historyRows) {
      const on = entry.id === id;
      item.toggleAttribute("data-opening", on);
      const button = item.querySelector(".history-delete");
      button.disabled = on;
      button.setAttribute("aria-busy", String(on));
      button.querySelector(".spinner")?.remove();
      if (on) button.append(element("span", "spinner"));
    }
    if (id) byId("cli-hint").textContent = "Opening the conversation…";
    else syncPicked();
  }
  function removeFromList(ids) {
    for (const id of ids) picked.delete(id);
    historyRows = historyRows.filter(({entry, item}) => {
      if (!ids.includes(entry.id)) return true;
      item.remove();
      return false;
    });
    historySelectionAnchor = undefined;
    byId("cli-empty").hidden = historyRows.length > 0;
    syncPicked();
  }
  // Deleting is instant on screen: the rows go at once and the Recycle Bin work queues in the background. A corner
  // note shows what is still running; a refused one comes back when the list is read again.
  let queued = 0;
  let deleteChain = Promise.resolve();
  let noteTimer;
  function taskNote(text, busy) {
    const note = byId("task-toast");
    clearTimeout(noteTimer);
    note.hidden = !text;
    note.querySelector(".spinner").hidden = !busy;
    note.lastElementChild.textContent = text;
    if (text && !busy) noteTimer = setTimeout(() => { note.hidden = true; }, 6000);
  }
  function queueDelete(ids) {
    removeFromList(ids);
    queued += ids.length;
    taskNote("Deleting " + queued + (queued === 1 ? " conversation…" : " conversations…"), true);
    deleteChain = deleteChain.then(async () => {
      let failed = 0;
      for (const id of ids) {
        try { await api.deleteHistory(id); } catch { failed++; }
        queued--;
        if (queued > 0) taskNote("Deleting " + queued + (queued === 1 ? " conversation…" : " conversations…"), true);
      }
      if (failed) {
        taskNote(failed + (failed === 1 ? " conversation was" : " conversations were") + " not deleted (open in a session, or the Recycle Bin refused).", false);
        api.listHistory().then(renderCliHistory).catch(() => {});
      } else if (queued === 0) taskNote("", false);
    });
  }
  // Second line of a saved conversation: the provider it ran on (left) and its tier or named model (right).
  function historyModel(entry) {
    const line = element("span", "history-model small muted");
    if (!entry.provider && !entry.model) { line.textContent = "Provider unknown"; return line; }
    const provider = entry.provider ? providerLabel(entry.provider, state.providers) : "Unknown provider";
    const model = entry.model ? modelLabel(state.providers, entry.provider, entry.model) : "";
    if (entry.provider && document.getElementById("i-p-" + entry.provider)) line.append(icon("p-" + entry.provider));
    // The provider sits at the left edge, its tier or model at the right.
    line.append(element("span", "history-provider", provider));
    if (model) line.append(element("span", "history-tier", model));
    return line;
  }
  function renderCliHistory(list) {
    picked.clear();
    historySelectionAnchor = undefined;
    byId("cli-empty").textContent = "No earlier conversations found.";
    byId("cli-empty").hidden = list.length > 0;
    historyRows = [...list].sort((a, b) => (b.modified ?? 0) - (a.modified ?? 0)).map((entry) => {
      const item = element("div", "history-item");
      const row = element("button", "history-row");
      row.type = "button";
      row.append(element("span", "", entry.title), historyModel(entry), element("span", "small muted mono", entry.cwd));
      row.addEventListener("click", (event) => {
        if (creating) return;
        if (event.ctrlKey || event.metaKey || event.shiftKey || picked.size) {
          const ids = historyRows.map(({entry}) => entry.id);
          historySelectionAnchor = pickListItem(picked, ids, entry.id, historySelectionAnchor, event);
          syncPicked();
          return;
        }
        form.dataset.resume = entry.id;
        form.requestSubmit();
      });
      // As "D and a number" in cli.bat: to the Recycle Bin, after a second click.
      const remove = element("button", "icon-button history-delete");
      remove.type = "button";
      remove.title = "Move to the Recycle Bin";
      remove.setAttribute("aria-label", "Delete conversation: " + entry.title);
      remove.append(icon("close"));
      remove.addEventListener("click", () => askConfirm({
        title: "Delete conversation?",
        text: entry.title + " moves to the Recycle Bin.",
        label: "Delete",
        run: async () => queueDelete([entry.id])
      }));
      item.append(row, remove);
      return {entry, item, row};
    });
    byId("cli-list").replaceChildren(...historyRows.map(({item}) => item));
    syncPicked();
  }
  byId("cli-list").addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a") {
      event.preventDefault();
      for (const {entry} of historyRows) picked.add(entry.id);
      syncPicked();
    }
  });
  // The same sliding hover as the side panel, over the whole row (the delete button included); it rests on the last row through the gaps.
  const historyList = byId("cli-list");
  const historySlide = highlighter(historyList, "history-indicator");
  historyList.addEventListener("pointerover", (event) => {
    const item = event.pointerType === "touch" ? null : event.target.closest?.(".history-item");
    if (item) historySlide.move(item);
  });
  historyList.addEventListener("pointerleave", () => historySlide.move(null));
  byId("cli-all").addEventListener("click", () => {
    if (picked.size === historyRows.length) picked.clear();
    else for (const {entry} of historyRows) picked.add(entry.id);
    syncPicked();
  });
  byId("cli-delete").addEventListener("click", () => {
    const ids = [...picked];
    askConfirm({
      title: ids.length === 1 ? "Delete conversation?" : "Delete " + ids.length + " conversations?",
      text: ids.length === 1 ? "It moves to the Recycle Bin." : "They move to the Recycle Bin.",
      label: "Delete",
      run: async () => queueDelete(ids)
    });
  });

  function syncNewModels(selected) {
    const provider = state.providers.find(({id}) => id === fields.provider.value);
    const preferred = provider?.id === "freemodels" && !(provider.models ?? []).includes(selected)
      ? undefined : selected;
    fillModels(fields.model, state.providers, fields.provider.value, preferred);
    const unavailable = new Set(provider?.unavailable_models ?? []);
    for (const option of fields.model.options) {
      option.disabled = unavailable.has(option.value);
      if (option.disabled) (option.querySelector("span:not(.mark)") ?? option).append(" (Unavailable)");
    }
    if (provider?.id === "freemodels") {
      const wanted = preferred && !unavailable.has(preferred) ? preferred : undefined;
      if (wanted && [...fields.model.options].some((option) => option.value === wanted)) {
        fields.model.value = wanted;
      } else {
        const options = [...fields.model.options];
        const pick = options.find((option) => option.value === "freemodels-standard" && !option.disabled)
          ?? options.find((option) => !option.disabled);
        fields.model.value = pick?.value ?? "";
      }
    }
    const errorNode = byId("new-error");
    if (errorNode) {
      const none = provider?.id === "freemodels" && fields.model.options.length > 0
        && ![...fields.model.options].some((option) => !option.disabled);
      const message = "FreeRouter has no model available right now. Choose another provider, or check FreeRouter under Connections.";
      if (none) {
        errorNode.textContent = message;
        errorNode.hidden = false;
      } else if (errorNode.textContent === message) {
        errorNode.textContent = "";
        errorNode.hidden = true;
      }
    }
  }

  async function openNew() {
    const inline = form.parentElement.id === "welcome-form";
    if ((!inline && newDialog.open) || dialogBusy) return;
    if (sheet.open) showPanel(false);
    const error = byId("new-error");
    error.hidden = true;
    setMode("new");
    fields.cwd.removeAttribute("aria-invalid");
    fields.cwd.value = "";
    fields.cwd.readOnly = true;
    for (const select of form.querySelectorAll("select")) select.replaceChildren();
    resetTests("provider", "model");
    if (!inline) newDialog.showModal();
    const stillOpen = () => inline || newDialog.open;
    const fill = (defaults, providers, keep) => {
      // From the start panel a new session starts on FreeRouter while one of its tiers is available, else on Claude.
      // From the chats page the dialog starts on what the focused chat uses.
      const free = providers.find(({id}) => id === "freemodels");
      const freeUp = free?.models?.some((model) => !free.unavailable_models?.includes(model));
      const current = inline ? undefined : active()?.meta;
      const reuse = current && selectableProviders(providers).some(({id, usable}) => id === current.provider && usable !== false);
      const start = keep?.provider ?? (reuse ? current.provider : freeUp ? "freemodels" : "claude");
      fillProviders(fields.provider, providers, start);
      syncNewModels(keep?.model ?? (reuse ? current.model : start === defaults.default_provider ? defaults.default_model : undefined));
      fillSelect(fields.effort, effortOptions.map((value) => [value, titleCase(value), effortMark(value)]), keep?.effort ?? (reuse && current.effort ? current.effort : defaults.default_effort));
      fillSelect(fields.permission_mode, Object.entries(modeLabels).map(([value, label]) => [value, label, "m-" + value]), keep?.permission_mode ?? (reuse && current.permission_mode ? current.permission_mode : defaults.default_permission_mode));
      if (!keep) fields.cwd.value = defaults.default_cwd ?? "";
    };
    api.listHistory().then((list) => { if (stillOpen() && !creating) renderCliHistory(list); }).catch(() => {
      const skeleton = byId("cli-list").querySelector(".skeleton");
      if (!skeleton) return; // the rows of the last open stay
      skeleton.remove();
      byId("cli-empty").textContent = "Could not load earlier conversations.";
      byId("cli-empty").hidden = false;
    });
    // Open on what was loaded before, so the form is never empty; the fresh lists replace it when they differ.
    const cached = newDefaults && state.providers.length ? state.providers : null;
    if (cached) {
      fill(newDefaults, cached);
      fields.cwd.readOnly = false;
      setNewBusy(false);
    } else setNewBusy(true);
    try {
      const [defaults, providers] = await Promise.all([api.getSettings(), actions.loadProviders({refresh: true})]);
      if (!stillOpen()) return;
      newDefaults = defaults;
      if (!cached) fill(defaults, providers);
      else if (JSON.stringify(providers) !== JSON.stringify(cached)) {
        const keep = Object.fromEntries(["provider", "model", "effort", "permission_mode"].map((key) => [key, fields[key].value || undefined]));
        fill(defaults, providers, keep);
      }
    } catch (failure) {
      if (!cached) {
        error.textContent = failure.message;
        error.hidden = false;
      }
    } finally {
      fields.cwd.readOnly = false;
      if (!creating) setNewBusy(false);
    }
  }

  let newDefaults = null;
  let dialogBusy = false;
  function setNewBusy(busy) {
    dialogBusy = busy;
    const button = byId("start-session");
    const choice = fields.model.selectedOptions[0];
    const hasModel = Boolean(fields.model.value && choice && !choice.disabled);
    button.disabled = busy || !hasModel;
    button.setAttribute("aria-busy", String(busy));
    button.querySelector(".spinner").hidden = !busy;
  }

  // A read-only text block with a copy icon button in its upper right corner.
  function infoEmbed(text) {
    const node = element("div", "info-embed");
    const pre = element("pre", "", text);
    pre.tabIndex = 0;
    const [copy, feedback] = copyButton(() => pre.textContent);
    node.append(pre, copy, feedback);
    return {node, set: (value) => { pre.textContent = value; }};
  }

  // Segmented tab bar that shows one body at a time.
  function segmentTabs(label, items) {
    const bar = element("div", "freemodels-tabs");
    bar.setAttribute("role", "tablist");
    bar.setAttribute("aria-label", label);
    bar.style.setProperty("--tabs", items.length);
    const buttons = new Map();
    let current = items[0][0];
    const pick = (name) => {
      current = name;
      for (const [key, , body] of items) {
        const on = key === name;
        buttons.get(key).setAttribute("aria-selected", String(on));
        buttons.get(key).tabIndex = on ? 0 : -1;
        body.hidden = !on;
      }
    };
    for (const [key, text, body] of items) {
      const button = element("button", "freemodels-tab", text);
      button.type = "button";
      button.setAttribute("role", "tab");
      button.addEventListener("click", () => pick(key));
      buttons.set(key, button);
      bar.append(button);
      body.classList.add("freemodels-segment");
    }
    bar.addEventListener("keydown", (event) => {
      const next = nextTab(current, [...buttons.keys()], event.key);
      if (next === null) return;
      event.preventDefault();
      pick(next);
      buttons.get(next).focus();
    });
    pick(current);
    const wrap = element("div", "freemodels-segments");
    wrap.append(bar, ...items.map(([, , body]) => body));
    return wrap;
  }

  let reportRequest = 0;
  async function openReport(key) {
    if (key === "details") key = "analytics";
    const stamp = ++reportRequest;
    const session = active();
    const meta = session?.meta;
    const tools = [...(session?.tools?.values() ?? [])];
    const edits = tools.filter(({name}) => name === "Edit" || name === "Write");
    const report = {
      analytics: ["Analytics", meta ? [
        "Current session",
        [labelProvider(meta.provider), modelLabel(state.providers, meta.provider, meta.model),
          meta.effort ? titleCase(meta.effort) + " effort" : "", modeLabels[meta.permission_mode], meta.cwd].filter(Boolean).join(" · "),
        ...(meta.project?.markers?.length ? ["Project markers: " + meta.project.markers.join(", ")] : []),
        "Health: " + (session?.status || "Unknown"),
        ...Object.values(meta.checkpoint?.active_tools || {}).map(tool => {
          const seconds = Math.max(0, Math.round(Date.now() / 1000 - tool.started_at));
          return "Active tool: " + tool.name + " (" + seconds + "s" + (seconds >= 120 ? "; long-running or awaiting permission" : "") + ")";
        }),
        ...(meta.checkpoint?.last_error_class ? ["Last classified error: " + meta.checkpoint.last_error_class] : []),
        ...(meta.checkpoint?.context ? ["Last measured context: " + meta.checkpoint.context.percent + "%",
          "MCP context share: " + meta.checkpoint.context.mcp_percent + "% (review enabled MCP servers if high)"] : []),

        ...Object.entries(meta.metrics || {}).map(([name, value]) => name.replaceAll("_", " ") + ": " + (typeof value === "number" ? value.toLocaleString(undefined, {maximumFractionDigits: 2}) : value)),
        ...(meta.checkpoint?.at ? ["Last checkpoint: " + new Date(meta.checkpoint.at * 1000).toLocaleString(),
          "Outcome: " + meta.checkpoint.outcome, ...Object.entries(meta.checkpoint.task_counts || {}).map(([status, count]) => status + " tasks: " + count)] : []),
        "", "Open sessions by provider",
        ...[...new Set(state.sessions.map(row => row.provider))].map(provider => {
          const rows = state.sessions.filter(row => row.provider === provider);
          const turns = rows.reduce((total, row) => total + (row.metrics?.turns ?? 0), 0);
          const errors = rows.reduce((total, row) => total + (row.metrics?.tool_errors ?? 0), 0);
          return labelProvider(provider) + ": " + rows.length + " sessions, " + turns + " turns, " + errors + " tool errors";
        })
      ].join("\n") || "No recorded turns yet." : "Select a session."],
      review: ["Review", edits.map(({name, input}) => name + " · " + (input?.file_path ?? "File change")).join("\n") || "No file changes recorded."],
      audit: ["Audit", tools.filter(({name}) => name).map(({name, complete, is_error: failed}) =>
        name + " · " + (failed ? "Failed" : complete ? "Complete" : "Running")).join("\n") || "No tool calls recorded."],
      board: ["Board", session?.todos.map(({content, status}) => titleCase(status.replaceAll("_", " ")) + " · " + content).join("\n")
        || "No tasks recorded."],
      share: ["Share session", "Copy this link to reopen this session in ClaudeBridge."]
    }[key];
    if (!report) return;
    const link = byId("info-link");
    byId("info-link-row").hidden = key !== "share";
    if (key === "share") {
      const url = new URL(location.href);
      url.searchParams.set("session", state.activeId);
      link.value = url.href;
    }
    setText("info-title", report[0]);
    setText("info-copy", report[1]);
    // Analytics splits into segmented tabs: session report, CLI/web transcript statistics, component diagnostics.
    const embeds = key === "analytics" ? [infoEmbed(report[1]), infoEmbed("Loading local transcript statistics…"), infoEmbed("Checking local components…")] : [];
    const infoBody = byId("info-body");
    byId("info-copy").hidden = embeds.length > 0;
    infoBody.hidden = !embeds.length;
    infoBody.replaceChildren(...(embeds.length ? [segmentTabs("Analytics", [["session", "Session", embeds[0].node],
      ["insights", "CLI and web", embeds[1].node], ["diagnostics", "Diagnostics", embeds[2].node]])] : []));
    const dialog = byId("info-dialog");
    dialog.dataset.size = key === "analytics" ? "medium" : "small";
    if (!dialog.open) dialog.showModal();
    if (key !== "analytics") return;
    const fill = async (index, load, format) => {
      let text;
      try {
        text = format(load ? await load() : {status: "Unavailable in demo mode."});
      } catch (error) {
        text = error.message;
      }
      if (stamp !== reportRequest || !dialog.open) return;
      embeds[index].set(text);
    };
    const plain = data => Object.entries(data).map(([key, value]) => key.replaceAll("_", " ") + ": " + value).join("\n");
    await Promise.all([
      fill(1, api.getInsights, data => {
        if (!data.sessions) return plain(data);
        const groups = new Map();
        for (const row of data.sessions) {
          const group = groups.get(row.origin) || {sessions: 0, calls: 0, errors: {}, models: {}};
          group.sessions++; group.calls += row.tool_calls;
          for (const [name, count] of Object.entries(row.tool_errors)) group.errors[name] = (group.errors[name] || 0) + count;
          for (const [model, usage] of Object.entries(row.models)) {
            const total = group.models[model] ||= {messages: 0, input_tokens: 0, output_tokens: 0, cache_read_input_tokens: 0};
            for (const field of Object.keys(total)) total[field] += usage[field] || 0;
          }
          groups.set(row.origin, group);
        }
        const lines = [data.scope, "", ...[...groups].flatMap(([origin, group]) => [
          origin + ": " + group.sessions + " conversations, " + group.calls + " tool calls",
          ...Object.entries(group.errors).map(([name, count]) => "  " + name.replaceAll("_", " ") + ": " + count),
          ...Object.entries(group.models).map(([name, usage]) => "  " + name + ": " + usage.messages + " responses, " +
            usage.input_tokens.toLocaleString() + " input, " + usage.output_tokens.toLocaleString() + " output, " +
            usage.cache_read_input_tokens.toLocaleString() + " cached tokens"), ""])];
        if (!groups.size) lines.push("No recent transcripts found.");
        return lines.join("\n").trimEnd();
      }),
      fill(2, api.getDiagnostics, plain)]);
  }

  // A dropdown inside a dialog sits on a box that can still move after it opens (scrollbar, layout, opening scale): keep it on its input.
  function followAnchor(menu) {
    const anchor = byId(menuAnchors[menu.id]);
    let last = "";
    const step = () => {
      if (!menu.matches(":popover-open")) return;
      const rect = anchor.getBoundingClientRect();
      const now = [rect.left, rect.top, rect.width, rect.height].join();
      if (now !== last) { last = now; positionMenu(menu); }
      requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function setupMenu(menu) {
    menu.addEventListener("toggle", (event) => {
      if (event.newState === "open") {
        positionMenu(menu);
        if ("fit" in menu.dataset) followAnchor(menu);
      } else {
        delete menu.dataset.placed;
        if (menu === slash) setSlashActive(null);
      }
    });
    menu.addEventListener("keydown", (event) => {
      if (menu === slash && ["Tab", "ArrowRight", "Enter"].includes(event.key)
          && !event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey
          && acceptSlashSuggestion()) {
        event.preventDefault();
        return;
      }
      if (!["ArrowUp", "ArrowDown"].includes(event.key)) return;
      if (menu === slash) {
        event.preventDefault();
        moveSlashActive(event.key === "ArrowDown" ? 1 : -1);
        return;
      }
      const options = [...menu.querySelectorAll("button:not([hidden]):not(:disabled)")];
      if (!options.length) return;
      event.preventDefault();
      const index = options.indexOf(document.activeElement);
      const step = event.key === "ArrowDown" ? 1 : -1;
      options[index < 0 ? (step === 1 ? 0 : options.length - 1) : (index + step + options.length) % options.length].focus();
    });
  }
  document.querySelectorAll(".menu").forEach(setupMenu);

  // Sliding underline on the bridge control icons (welcome corner and side-panel footer).
  const welcomeBar = document.querySelector(".welcome");
  if (welcomeBar) underliner(welcomeBar, () => [...welcomeBar.querySelectorAll(":scope > .icon-button")]);
  const footerBar = document.querySelector(".side-panel-footer");
  if (footerBar) underliner(footerBar, () => [...footerBar.querySelectorAll(".icon-button")]);
  // Buttons side by side in a dialog slide one hover between them, with the curved left line (bottom line in the confirmation dialog).
  const wireActions = (root) => root.querySelectorAll?.(".dialog-actions").forEach((actions) => {
    if (actions.dataset.slide === undefined) underliner(actions, () => [...actions.querySelectorAll(":scope > button:not(.primary):not(.icon-button)")], actions.closest("#confirm-action") ? "bottom" : "left");
  });
  wireActions(document);

  // The start panel's selects keep their native element (hidden) for the value and the form logic, and show the footer's dropdown instead.
  let dropdownCount = 0;
  function enhanceDropdown(select) {
    if ("enhanced" in select.dataset || select.hasAttribute("data-plain")) return;
    select.dataset.enhanced = "";
    const key = select.name || select.id || "select" + ++dropdownCount;
    let id = "dd-" + key;
    for (let n = 2; document.getElementById(id); n++) id = "dd-" + key + n;
    const trigger = element("button", "dropdown-button");
    trigger.type = "button";
    trigger.id = id;
    trigger.setAttribute("popovertarget", id + "-menu");
    const menu = element("div", "menu");
    menu.id = id + "-menu";
    menu.setAttribute("popover", "");
    menu.setAttribute("aria-label", key.replace(/[_-]/g, " ") + " options");
    menu.dataset.fit = "";
    (select.form ?? select.closest("dialog") ?? document.body).append(menu); // inside the form or dialog, so a modal does not make it inert
    setupScrollFade(wrapScrollBody(menu, "menu-body"));
    setupMenu(menu);
    menuAnchors[menu.id] = id;
    // The hidden select stays first: a label's hover state goes to its first labelable child, so the trigger no longer lights up while only the label text is hovered.
    select.after(trigger);
    select.hidden = true;
    for (const attribute of ["autofocus", "aria-describedby"]) if (select.hasAttribute(attribute)) trigger.setAttribute(attribute, select.getAttribute(attribute) ?? "");
    if (select.id) trigger.setAttribute("aria-labelledby", select.labels?.[0]?.id ?? "");
    if (!trigger.getAttribute("aria-labelledby")) trigger.removeAttribute("aria-labelledby");
    const copy = (node) => [...node.childNodes].map((child) => child.cloneNode(true));
    const refresh = () => {
      trigger.disabled = select.disabled;
      const chosen = select.selectedOptions[0];
      trigger.replaceChildren(...(chosen ? copy(chosen) : []), icon("down"));
      menuContent(menu).replaceChildren(...[...select.children].map((node) => {
        if (node.tagName === "HR") return element("hr");
        const item = element("button");
        item.type = "button";
        item.append(...copy(node));
        item.disabled = node.disabled;
        item.setAttribute("aria-pressed", String(node === chosen));
        item.addEventListener("click", () => {
          menu.hidePopover();
          trigger.focus();
          if (select.value === node.value) return;
          select.value = node.value;
          select.dispatchEvent(new Event("change", {bubbles: true}));
        });
        return item;
      }));
    };
    new MutationObserver(refresh).observe(select, {childList: true, subtree: true, attributes: true, attributeFilter: ["disabled"]});
    select.addEventListener("change", refresh);
    trigger.addEventListener("keydown", (event) => {
      if (event.key !== "ArrowDown") return;
      event.preventDefault();
      refresh();
      if (!menu.matches(":popover-open")) menu.showPopover({source: trigger});
      positionMenu(menu);
      menu.querySelector("button:not(:disabled)")?.focus();
    });
    refresh();
  }
  // Every select in the app is shown as this dropdown, also those built later (Connections, workflow).
  const enhanceAll = (root) => root.querySelectorAll?.("select").forEach(enhanceDropdown);
  enhanceAll(document);
  new MutationObserver((records) => {
    for (const {addedNodes} of records) for (const node of addedNodes) {
      if (node.nodeType !== 1) continue;
      if (node.matches("select")) enhanceDropdown(node);
      enhanceAll(node);
      wireActions(node);
      if (node.matches(".dialog-actions")) wireActions(node.parentElement);
    }
  }).observe(document.body, {childList: true, subtree: true});

  for (const [menuId, anchorId] of Object.entries(menuAnchors)) {
    if (menuId === "slash-menu") continue;
    byId(anchorId).addEventListener("keydown", (event) => {
      if (event.key !== "ArrowDown") return;
      const menu = byId(menuId);
      event.preventDefault();
      if (!menu.matches(":popover-open")) menu.showPopover({source: event.currentTarget});
      positionMenu(menu);
      menu.querySelector("button:not(:disabled)")?.focus();
    });
  }

  document.addEventListener("click", (event) => {
    const report = event.target.closest("[data-report]");
    if (report) openReport(report.dataset.report);
    const close = event.target.closest("[data-close]");
    if (close) byId(close.dataset.close).close();
  });

  sheet.addEventListener("click", (event) => {
    if (event.target !== sheet) return;
    const rect = sheet.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right
      || event.clientY < rect.top || event.clientY > rect.bottom) sheet.close();
  });

  // A click on a dialog's backdrop closes it. Both press and release must land there, so that
  // selecting text in a field and letting go outside does not close it.
  const backdropPress = new WeakSet();
  const outsideDialog = (dialog, event) => {
    const rect = dialog.getBoundingClientRect();
    return event.clientX < rect.left || event.clientX > rect.right
      || event.clientY < rect.top || event.clientY > rect.bottom;
  };
  function canDismissDialog(dialog) {
    if (dialog === newDialog && creating) return false;
    if (dialog === confirmDialog && byId("confirm-yes").disabled) return false;
    return !dialog.querySelector("[data-close]:disabled, [data-dismiss]:disabled");
  }
  document.addEventListener("pointerdown", (event) => {
    const dialog = event.target instanceof Element ? event.target.closest("dialog[open]") : null;
    if (dialog && event.target === dialog && outsideDialog(dialog, event)) backdropPress.add(dialog);
  });
  document.addEventListener("click", (event) => {
    const dialog = event.target instanceof Element ? event.target.closest("dialog[open]") : null;
    if (!dialog || event.target !== dialog || !backdropPress.has(dialog)) return;
    backdropPress.delete(dialog);
    if (outsideDialog(dialog, event) && canDismissDialog(dialog)) dialog.close();
  });

  panelButton.addEventListener("click", () => showPanel(panel.hidden));
  byId("chat-context").addEventListener("click", () => {
    showPanel(true, "activity");
    byId("activity").dispatchEvent(new CustomEvent("reveal-section", {detail: "context"}));
  });
  for (const tab of panelTabs) {
    tab.addEventListener("click", () => switchPanel(tab.getAttribute("aria-controls")));
    tab.addEventListener("keydown", (event) => {
      if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
      const index = panelTabs.indexOf(tab);
      const other = (index + 1) % panelTabs.length;
      const target = {ArrowLeft: other, ArrowRight: other, Home: 0, End: panelTabs.length - 1}[event.key];
      if (target === undefined) return;
      event.preventDefault();
      panelTabs[target].click();
      panelTabs[target].focus();
    });
  }
  byId("close-sheet").addEventListener("click", () => showPanel(false));
  sheet.addEventListener("close", () => {
    if (narrow.matches && !sheet.open) {
      actions.setPanelOpen(false);
      savePanelPrefs();
      syncPanel();
      if (document.activeElement !== byId("chat-query") && !document.querySelector("dialog:modal")) panelButton.focus();
    }
  });

  const confirmDialog = byId("confirm-action");
  const confirmCancel = confirmDialog.querySelector("[data-close]");
  let confirmRun = null;
  function askConfirm({title, text, label, run, danger = true}) {
    byId("confirm-heading").textContent = title;
    byId("confirm-copy").textContent = text;
    byId("confirm-yes").textContent = label;
    byId("confirm-yes").classList.toggle("error", danger);
    byId("confirm-error").hidden = true;
    confirmRun = run;
    confirmDialog.showModal();
    byId("confirm-yes").focus();
  }
  confirmDialog.addEventListener("cancel", (event) => {
    if (byId("confirm-yes").disabled) event.preventDefault();
  });
  confirmDialog.querySelector("form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const yes = byId("confirm-yes");
    if (yes.disabled) return;
    yes.disabled = confirmCancel.disabled = true;
    try {
      await confirmRun();
      confirmDialog.close();
    } catch (failure) {
      byId("confirm-error").textContent = failure.message;
      byId("confirm-error").hidden = false;
    } finally {
      yes.disabled = confirmCancel.disabled = false;
      if (confirmDialog.open && document.activeElement === document.body) yes.focus();
    }
  });

  // Updates ClaudeBridge from its latest release: the bridge stops, a script updates the files and starts it again.
  const notice = (title, text) => askConfirm({title, text, label: "OK", danger: false, run: async () => {}});
  function showBridgeStatus(text, ...controls) {
    const box = element("div", "bridge-status");
    const note = element("p", "muted", text);
    note.setAttribute("role", "status");
    box.append(note, ...controls);
    const swap = () => {
      app.hidden = true;
      document.body.append(box);
      controls[0]?.focus();
    };
    if (document.startViewTransition && !document.hidden) document.startViewTransition(swap);
    else swap();
    return note;
  }
  // The health check names the bridge's process, so a restart too quick to be seen as "down" still counts.
  const bridgePid = () => fetch("../health", {cache: "no-store"}).then((response) => response.json()).then((health) => health.pid);
  // A bridge restart reloads through the boot splash (index.html reads ?boot=1 and strips it), as loading.html does.
  const reloadWithSplash = () => { const url = new URL(location.href); url.searchParams.set("boot", "1"); location.replace(url); };
  function whenNewBridge(old, ready) {
    async function poll() {
      try {
        if (await bridgePid() !== old) return ready();
      } catch { /* not up yet */ }
      setTimeout(poll, 1000);
    }
    setTimeout(poll, 1000);
  }
  function waitForUpdate(old) {
    const note = showBridgeStatus("Updating ClaudeBridge. This page reloads when the bridge is back.");
    whenNewBridge(old, async () => {
      const {log} = await api.updateLog().catch(() => ({log: ""}));
      if (/failed/i.test(log)) note.textContent = log + " The old version is running again. Reload this page.";
      else reloadWithSplash();
    });
  }
  for (const update of document.querySelectorAll(".update-bridge")) {
    update.addEventListener("click", async () => {
      let status;
      const result = await press(update, async () => { status = await api.updateStatus(); },
        {lazy: true, tip: () => status.available ? "Update available" : "Up to date", failTip: "Check failed"});
      if (!result) return;
      if (!result.ok) { notice("Could not check for an update", result.error.message); return; }
      if (!status.available) return notice("ClaudeBridge is up to date", status.message);
      askConfirm({
        title: "Update ClaudeBridge?",
        text: status.message + " The bridge restarts when no session is working; stop running answers first.",
        label: "Update",
        danger: false,
        run: async () => {
          const old = await bridgePid().catch(() => undefined);
          await api.applyUpdate();
          confirmDialog.close();
          waitForUpdate(old);
        }
      });
    });
  }

  for (const restart of document.querySelectorAll(".restart-bridge")) {
    restart.addEventListener("click", () => askConfirm({
      title: "Restart the bridge?",
      text: "It starts again in the background. Wait for running answers to finish, or stop them first.",
      label: "Restart bridge",
      run: async () => {
        const old = await bridgePid().catch(() => undefined);
        await api.restartBridge();
        confirmDialog.close();
        showBridgeStatus("Restarting ClaudeBridge. This page reloads when the bridge is back.");
        whenNewBridge(old, reloadWithSplash);
      }
    }));
  }

  // Ends the bridge and every session, as Ctrl+C in its terminal does.
  for (const stop of document.querySelectorAll(".stop-bridge")) {
    stop.addEventListener("click", () => askConfirm({
      title: "Stop the bridge?",
      text: "This ends every session here, and the terminal sessions that use the bridge. Wait for running answers to finish, or stop them first.",
      label: "Stop bridge",
      run: async () => {
        const old = await bridgePid().catch(() => undefined);
        const {start} = await api.stopBridge();
        confirmDialog.close();
        if (!start) {
          showBridgeStatus("The bridge is stopped. Start it again with web.bat to use the web UI.");
          return;
        }
        const button = element("button", "primary", "Start bridge");
        button.type = "button";
        const note = showBridgeStatus("The bridge is stopped.", button);
        button.addEventListener("click", () => {
          note.textContent = "Starting the bridge. If the browser asks, allow it to open the link. This page reloads when the bridge is back.";
          location.href = start;
        });
        whenNewBridge(old, reloadWithSplash);
      }
    }));
  }
  byId("session-search").addEventListener("input", syncRows);
  function selectMatchingSessions() {
    for (const id of matchingSessionIds) pickedSessions.add(id);
    syncRows();
  }
  byId("session-rows").addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "a") {
      event.preventDefault();
      selectMatchingSessions();
    }
  });
  const selectAllSessions = byId("sessions-select-all");
  selectAllSessions.addEventListener("click", selectMatchingSessions);
  byId("sessions-clear").addEventListener("click", () => {
    pickedSessions.clear();
    sessionSelectionAnchor = undefined;
    syncRows();
    selectAllSessions.focus();
  });
  byId("sessions-delete").addEventListener("click", () => {
    const ids = new Set(pickedSessions);
    askConfirm({
      title: ids.size === 1 ? "Delete session?" : "Delete " + ids.size + " sessions?",
      text: "Saved Claude conversation files stay on disk.",
      label: "Delete",
      run: async () => {
        for (const id of ids) {
          if (state.sessions.some((session) => session.id === id)) await closeSession(id);
          ids.delete(id);
          pickedSessions.delete(id);
        }
        syncRows();
        if (!state.sessions.length) showPanel(false);
        else confirmDialog.addEventListener("close", () => {
          if (!panel.hidden && !sessions.hidden) byId("session-search").focus();
        }, {once: true});
      }
    });
  });

  // Alt+Right opens the next tab, Alt+Left the previous one, in the order shown.
  document.addEventListener("keydown", (event) => {
    if (onMcp() || onProviders() || !event.altKey || event.ctrlKey || event.metaKey || event.shiftKey || document.querySelector("dialog:modal")) return;
    const order = [...tabItems().values()].flat();
    const step = {ArrowRight: 1, ArrowLeft: -1}[event.key];
    if (!order.length || !step) return;
    event.preventDefault();
    const at = order.findIndex(({id}) => id === state.activeId);
    actions.select(order[(at + step + order.length) % order.length].id);
  });

  byId("new-button").addEventListener("click", openNew);
  byId("tab-new").addEventListener("click", openNew);
  fields.provider.addEventListener("change", () => {
    syncNewModels();
    setNewBusy(false);
  });
  newDialog.addEventListener("close", () => {
    if (document.activeElement === document.body) panelButton.focus();
  });
  newDialog.addEventListener("cancel", (event) => {
    if (creating) event.preventDefault();
  });
  // Resolves once a session's event stream is open and its history has stopped arriving (nothing new for 300 ms), or
  // after a wait of up to 8 s. Only changes to that session count; other store updates must not restart the wait.
  function sessionLoaded(id, cap = 8000) {
    return new Promise((resolve) => {
      let quiet;
      let seen;
      const done = () => { clearTimeout(quiet); clearTimeout(limit); off(); resolve(); };
      const check = () => {
        const target = state.byId[id];
        if (target?.connection !== "open" || target.loading === true) return;
        const signature = target.messages.length + ":" + (target.tools?.size ?? 0) + ":" + target.status;
        if (signature === seen && quiet) return;
        seen = signature;
        clearTimeout(quiet);
        quiet = setTimeout(done, 300);
      };
      const off = store.subscribe(check);
      const limit = setTimeout(done, cap);
      check();
    });
  }
  let creating = false;
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (creating || (dialogBusy && !form.dataset.resume)) return; // a saved conversation does not wait for the lists of the form
    const resume = form.dataset.resume;
    delete form.dataset.resume;
    // A resumed conversation brings its own folder and settings: the server reads them from the conversation.
    const values = resume ? {resume} : Object.fromEntries(new FormData(form));
    const error = byId("new-error");
    if (!resume) values.cwd = values.cwd.trim();
    if (!resume && !values.cwd) {
      error.textContent = "Enter a folder path.";
      error.hidden = false;
      fields.cwd.setAttribute("aria-invalid", "true");
      fields.cwd.focus();
      return;
    }
    creating = true;
    const inline = form.parentElement.id === "welcome-form";
    const card = welcome.querySelector(".welcome-card");
    let slowTimer;
    if (inline) {
      // The card switches off at once; the chat appears only when the session and its history are loaded.
      holdWelcome = true;
      card.style.animation = "vt-crt-off 460ms cubic-bezier(.55, 0, .35, 1) both";
      slowTimer = setTimeout(() => { byId("slow-toast").hidden = false; }, 460); // as soon as the card is off
    }
    const cancel = form.querySelector('[data-close="new-session"]');
    cancel.disabled = true;
    error.hidden = true;
    setNewBusy(true);
    if (resume) setOpening(resume);
    try {
      const created = await actions.createSession(values);
      if (inline) await sessionLoaded(created.id);
      holdWelcome = false;
      if (newDialog.open) newDialog.close();
      render();
      prompt.focus();
    } catch (failure) {
      error.textContent = failure.message;
      error.hidden = false;
      if (inline) card.style.animation = "vt-crt-on 460ms cubic-bezier(.2, .6, .3, 1) both"; // the card switches back on
    } finally {
      holdWelcome = false;
      clearTimeout(slowTimer);
      byId("slow-toast").hidden = true;
      creating = false;
      if (resume) setOpening(null);
      cancel.disabled = false;
      setNewBusy(false);
      if (newDialog.open && document.activeElement === document.body) byId("start-session").focus();
    }
  });
  fields.cwd.addEventListener("input", () => fields.cwd.removeAttribute("aria-invalid"));
  bindBrowse(form.querySelector("[data-browse]"), fields.cwd, api);

  // Test buttons: the provider (is it reachable) or the chosen model (a one-word answer; costs a few tokens).
  // Press feedback comes from press.mjs: spinner while testing, then a check or cross with the server's message in a popover.
  const testButtons = {provider: form.querySelector('[data-test="provider"]'), model: form.querySelector('[data-test="model"]')};
  const testRuns = {provider: 0, model: 0};
  const resetTests = (...kinds) => { for (const kind of kinds) testRuns[kind]++; };
  fields.provider.addEventListener("change", () => resetTests("provider", "model"));
  fields.model.addEventListener("change", () => resetTests("model"));
  for (const [kind, button] of Object.entries(testButtons)) {
    button.addEventListener("click", () => {
      const model = kind === "model";
      if (!fields.provider.value || (model && !fields.model.value)) return;
      const run = ++testRuns[kind];
      const stale = "The choice changed. Test again.";
      press(button, async () => {
        const {ok, message} = await api.testRoute(fields.provider.value, model ? fields.model.value : undefined);
        if (run !== testRuns[kind]) throw new Error(stale);
        if (!ok) throw new Error(message);
        return message;
      }, {lazy: true, tip: (message) => message || "Works"});
    });
  }

  byId("share-button").addEventListener("click", () => openReport("share"));
  byId("folder-button").addEventListener("click", () => runAction("patch", () => actions.setFolder()));
  for (const id of ["action-mcp", "welcome-mcp"]) byId(id).addEventListener("click", () => { location.hash = "#mcp"; });
  for (const id of ["action-providers", "welcome-providers"]) byId(id).addEventListener("click", () => { location.hash = "#providers"; });

  function bindSessionDialog(dialogId, triggerId, kind, operation) {
    const dialog = byId(dialogId);
    const form = dialog.querySelector("form");
    const input = form.elements.namedItem("title");
    const error = form.querySelector('[role="alert"]');
    const cancel = form.querySelector('[data-close]');
    const submit = form.querySelector('[type="submit"]');
    let sessionId;
    byId(triggerId).addEventListener("click", () => {
      if (!active()) return;
      sessionId = state.activeId;
      error.hidden = true;
      if (input) input.value = active().meta.title;
      dialog.showModal();
      input?.select();
    });
    dialog.addEventListener("cancel", (event) => {
      if (submit.disabled) event.preventDefault();
    });
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (submit.disabled || state.activeId !== sessionId) return;
      const title = input?.value.trim();
      if (input && !title) {
        error.textContent = "Enter a session title.";
        error.hidden = false;
        input.focus();
        return;
      }
      error.hidden = true;
      submit.disabled = cancel.disabled = true;
      if (input) input.readOnly = true;
      const success = await runAction(kind, (id) => operation(id, title), (failure) => {
        error.textContent = failure.message;
        error.hidden = false;
      });
      submit.disabled = cancel.disabled = false;
      if (input) input.readOnly = false;
      if (success) dialog.close();
      else (input ?? submit).focus();
    });
  }

  function startRename() {
    const session = active();
    if (!session || actionPending("patch")) return;
    const input = byId("chat-name-input");
    if (!renaming) {
      renaming = true;
      input.value = session.meta.title || "";
      input.maxLength = CHAT_TITLE_LIMIT;
      byId("chat-name").hidden = true;
      input.hidden = false;
      byId("chat-rename").hidden = true;
      byId("chat-save").hidden = false;
    }
    input.focus();
    input.select();
  }
  function stopRename() {
    renaming = false;
    const input = byId("chat-name-input");
    input.hidden = true;
    input.disabled = false;
    byId("chat-name").hidden = false;
    byId("chat-rename").hidden = false;
    byId("chat-save").hidden = true;
  }
  async function commitRename() {
    if (!renaming) return;
    const input = byId("chat-name-input");
    const session = active();
    const raw = input.value.trim();
    const title = raw.slice(0, CHAT_TITLE_LIMIT);
    if (!session || !title || raw === (session.meta.title || "")) {
      stopRename();
      render();
      return;
    }
    renaming = false;
    input.disabled = true;
    await runAction("patch", async (id) => {
      const updated = await api.patchSession(id, {title});
      dispatch({type: "ui:session", session: updated});
    });
    stopRename();
    render();
  }
  byId("chat-rename").addEventListener("click", startRename);
  byId("chat-save").addEventListener("click", commitRename);
  byId("chat-name-input").addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    if (event.key === "Enter") {
      event.preventDefault();
      commitRename();
    } else if (event.key === "Escape") {
      event.preventDefault();
      stopRename();
      render();
      byId("chat-rename").focus();
    }
  });
  async function closeSession(id) {
    await actions.closeSession(id);
    drafts.delete(id);
    sendingDrafts.delete(id);
    persistDraft(id, "");
  }

  bindSessionDialog("end-session", "action-end", "delete", closeSession);
  byId("dismiss-banner").addEventListener("click", () => {
    if (active()?.notice) dispatch({type: "ui:dismiss", session_id: state.activeId});
    else initialError = "";
    render();
    const target = waiting() && !byId("permission").hidden ? byId("allow")
      : prompt.disabled ? panelButton : byId("add-button");
    target.focus();
  });
  byId("permission-prev").addEventListener("click", () => actions.setPermissionPage((active()?.permissionPage ?? 0) - 1));
  byId("permission-next").addEventListener("click", () => actions.setPermissionPage((active()?.permissionPage ?? 0) + 1));
  byId("permission").addEventListener("click", async (event) => {
    const action = event.target.closest("[data-permission]")?.dataset.permission;
    const request = active()?.pendingPermission;
    if (!action || !request) return;
    const id = state.activeId;
    const success = await runAction("permission", () => actions.answerPermission(request.request_id,
      action === "deny" ? "deny" : "allow", action === "always"));
    if (!success && state.activeId === id && active()?.pendingPermission === request) byId("allow").focus();
  });

  if (fake) {
    document.querySelector(".app").setAttribute("data-fake", "");
    document.querySelector(".demo-switcher").hidden = false;
  }
  byId("attach-example").textContent = "Attach files";
  byId("attach-example").addEventListener("click", () => {
    byId("add-menu").hidePopover();
    byId("file-input").click();
  });
  byId("file-input").addEventListener("change", ({target}) => {
    addFiles([...target.files]);
    target.value = "";
  });
  prompt.addEventListener("paste", (event) => {
    const files = [...(event.clipboardData?.files ?? [])];
    if (!files.length) return;
    event.preventDefault();
    addFiles(files);
  });
  const composerBox = byId("composer");
  composerBox.addEventListener("dragover", (event) => {
    if (![...(event.dataTransfer?.types ?? [])].includes("Files")) return;
    event.preventDefault();
    composerBox.dataset.drop = "";
  });
  composerBox.addEventListener("dragleave", () => delete composerBox.dataset.drop);
  composerBox.addEventListener("drop", (event) => {
    delete composerBox.dataset.drop;
    if (!event.dataTransfer?.files.length) return;
    event.preventDefault();
    addFiles([...event.dataTransfer.files]);
  });
  byId("show-slash").addEventListener("click", () => {
    byId("add-menu").hidePopover();
    showSlash();
  });
  slash.addEventListener("click", (event) => {
    const command = event.target.closest("button[data-command]");
    if (!command) return;
    sendText(command.dataset.command);
    if (!prompt.disabled) prompt.focus();
  });
  slash.addEventListener("focusin", (event) => {
    const option = event.target.closest("button[data-command]");
    if (option && !option.hidden) setSlashActive(option);
  });
  slash.addEventListener("pointerover", (event) => {
    if (event.pointerType === "touch") return;
    const option = event.target.closest("button[data-command]");
    if (option && !option.hidden) setSlashActive(option);
  });

  function filterSlash() {
    syncComposer();
    if (acceptingSlash) return;
    const value = prompt.value.trimStart();
    if (/^\/\S*$/.test(value)) showSlash(value, false);
    else if (slash.matches(":popover-open")) slash.hidePopover();
  }
  const promptHistoryEntries = () => (active()?.messages ?? [])
    .filter((message) => message.role === "user")
    .map((message) => textOf(message))
    .filter((text) => text.trim() !== "");
  const setPromptHistoryText = (text) => {
    prompt.value = text;
    const end = editorText().length;
    prompt.setSelectionRange(end, end);
    syncComposer();
  };
  prompt.addEventListener("compositionend", filterSlash);
  prompt.addEventListener("input", (event) => {
    if (!event.isComposing) filterSlash();
  });
  prompt.addEventListener("keydown", (event) => {
    if (event.isComposing || event.keyCode === 229) return;
    const suggestion = slashSuggestion();
    if (suggestion && ["Tab", "ArrowRight", "Enter"].includes(event.key)
        && !event.shiftKey && !event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault();
      acceptSlashSuggestion();
      return;
    }
    if ((event.key === "ArrowDown" || event.key === "ArrowUp") && slash.matches(":popover-open")) {
      event.preventDefault();
      moveSlashActive(event.key === "ArrowDown" ? 1 : -1);
      return;
    }
    if (event.key === "ArrowUp" || event.key === "ArrowDown") {
      const entries = promptHistoryEntries();
      if (event.key === "ArrowUp") {
        if (!promptHistory) {
          if (prompt.value !== "" || !entries.length) return;
          promptHistory = {index: entries.length, draft: prompt.value};
        }
        event.preventDefault();
        if (promptHistory.index > 0) {
          promptHistory.index -= 1;
          setPromptHistoryText(entries[promptHistory.index]);
        }
        syncPromptHistoryIndicator(entries);
        return;
      }
      if (!promptHistory) return;
      event.preventDefault();
      if (promptHistory.index >= entries.length - 1) {
        const draft = promptHistory.draft;
        promptHistory = null;
        setPromptHistoryText(draft);
      } else {
        promptHistory.index += 1;
        setPromptHistoryText(entries[promptHistory.index]);
      }
      syncPromptHistoryIndicator(entries);
      return;
    }
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      if (busy()) sendText(prompt.value, event.ctrlKey || event.metaKey);
      else if (!send.disabled) byId("composer").requestSubmit();
    }
  });
  byId("composer").addEventListener("submit", (event) => {
    event.preventDefault();
    if (send.getAttribute("aria-disabled") === "true") return;
    if (busy() && !prompt.value.trim()) {
      const held = (active()?.waiting ?? []).map((item) => item.text);
      if (held.length) prompt.value = held.join("\n");
      runAction("stop", () => actions.stop());
    } else sendText(prompt.value);
  });

  byId("session-status-toggle").addEventListener("click", ({currentTarget}) => {
    currentTarget.ariaExpanded = String(currentTarget.ariaExpanded !== "true");
  });
  narrow.addEventListener("change", () => {
    initialViewport = Math.max(innerHeight, window.visualViewport?.height ?? 0);
    syncLayout();
  });
  window.addEventListener("resize", scheduleViewport);
  window.visualViewport?.addEventListener("resize", scheduleViewport);
  document.addEventListener("focusin", scheduleViewport);
  document.addEventListener("focusout", scheduleViewport);
  store.subscribe(scheduleRender);
  setInterval(() => {
    if (startedAt != null) setText("elapsed", elapsed((Date.now() - startedAt) / 1000));
    if (liveSince != null) tickLive();
  }, 1000);
  setInterval(() => { if (active()?.meta.provider === "codex") refreshQuota(); }, 60000);
  // Only the open session streams events; the other tabs learn their state (for the dots) from the list.
  let pollingSessions = false;
  setInterval(async () => {
    if (document.hidden || state.sessions.length < 2 || pollingSessions) return;
    pollingSessions = true;
    try {
      const known = new Set(state.sessions.map(({id}) => id));
      const rows = await api.listSessions();
      const current = new Set(state.sessions.map(({id}) => id));
      dispatch({type: "ui:sessions", sessions: rows.filter(({id}) => id !== state.activeId && (!known.has(id) || current.has(id)))});
    } catch { /* the next tick tries again */ }
    finally { pollingSessions = false; }
  }, 3000);
  window.addEventListener("hashchange", syncOverlay);
  // Picking or starting a session from the MCP or Connections modal goes back to the chat.
  for (const id of ["tab-list", "tab-new", "new-button"]) {
    byId(id).addEventListener("click", () => { if (onMcp() || onProviders()) location.hash = ""; });
  }
  syncOverlay();
  switchPanel(panelMode);
  syncLayout();
  render();

  const ready = (async () => {
    api.getSettings().then((defaults) => { newDefaults ??= defaults; }).catch(() => {});
    const [list, catalog] = await Promise.allSettled([api.listSessions(), actions.loadProviders()]);
    sessionLoading = false;
    if (catalog.status === "rejected") alertFailure(catalog.reason);
    if (list.status === "fulfilled") {
      dispatch({type: "ui:sessions", sessions: list.value});
      const requested = new URLSearchParams(location.search).get("session");
      let saved = null;
      try { saved = localStorage.getItem(activeKey); } catch { /* none saved */ }
      const initial = list.value.find(({id}) => id === requested) ?? list.value.find(({id}) => id === saved) ?? list.value[0];
      if (state.activeId === null && initial) actions.select(initial.id);
    } else {
      alertFailure(list.reason);
    }
    scheduleRender();
    // Show the app only once its first real layout exists: no placeholder labels or wrong screen flash first.
    requestAnimationFrame(() => requestAnimationFrame(() => document.documentElement.classList.remove("hydrating", "sessions-loading")));
    if (document.documentElement.classList.contains("booting")) bootIntoView();
  })();

  // Arriving from loading.html: once the first screen is laid out, the bridge lines become its outline.
  async function bootIntoView() {
    const frames = (n) => new Promise((done) => { const step = () => (--n ? requestAnimationFrame(step) : done()); requestAnimationFrame(step); });
    await frames(3);
    for (let waited = 0; welcomeShown && !fields.provider.options.length && waited < 1500; waited += 50) await new Promise((r) => setTimeout(r, 50));
    await frames(3);
    playBoot(document.querySelector(welcomeShown ? ".welcome-card" : ".composer"));
  }

  return {
    ready,
    showPreview(name) {
      showPanel(false);
      if (slash.matches(":popover-open")) slash.hidePopover();
      render();
      if (name === "tools" || name === "diffs") {
        for (const id of name === "tools" ? ["bash", "bash-error"] : ["edit", "write"]) {
          expanded.add(id);
          cards.delete(id);
        }
      }
      render();
      if (name === "idle") thread.scrollTop = 0;
      if (name === "commands") showSlash();
      if (name === "sessions") showPanel(true, "sessions");
      if (name === "new") openNew();
      if (name === "environment" || name === "context") {
        showPanel(true, "activity");
        requestAnimationFrame(() => panel.querySelector(name === "context" ? ".context-section" : ".env-section")
          ?.scrollIntoView({block: "start"}));
      }
      if (name === "tools" || name === "diffs") {
        const card = cards.get(name === "tools" ? "powershell" : "edit")?.node;
        card?.scrollIntoView({block: "nearest"});
      }
      if (name === "todo") thread.scrollTop = thread.scrollHeight;
    }
  };
}
