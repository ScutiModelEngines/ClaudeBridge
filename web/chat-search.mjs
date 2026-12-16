const textBlock = "p, li, pre, td, th, h1, h2, h3, h4, h5, h6, summary, .diff-row, .card-toggle";
const searchContent = ".message-markdown, .thinking-block, .activity";

function findMatches(history, query) {
  const literal = query.replace(/[.*+?^$(){}|[\]\\]/g, "\\$&");
  const pattern = new RegExp(literal, "giu");
  const walker = document.createTreeWalker(history, NodeFilter.SHOW_TEXT);
  const matches = [];
  let block;
  let nodes = [];
  let chunks = [];
  let length = 0;

  function scanBlock() {
    let start = 0;
    let end = 0;
    for (const match of chunks.join("").matchAll(pattern)) {
      const stop = match.index + match[0].length;
      while (nodes[start + 1]?.offset <= match.index) start++;
      end = Math.max(start, end);
      while (nodes[end + 1]?.offset < stop) end++;
      const range = new Range();
      range.setStart(nodes[start].node, match.index - nodes[start].offset);
      range.setEnd(nodes[end].node, stop - nodes[end].offset);
      matches.push(range);
    }
  }

  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const parent = node.parentElement;
    if (!node.length || !parent.closest(searchContent)
      || parent.closest(".code-toolbar, .sr-only, .card-status, .diff-row > span")) continue;
    const nextBlock = parent.closest(textBlock) ?? parent;
    if (nextBlock !== block) {
      scanBlock();
      block = nextBlock;
      nodes = [];
      chunks = [];
      length = 0;
    }
    nodes.push({node, offset: length});
    chunks.push(node.data);
    length += node.length;
  }
  scanBlock();
  return matches;
}

export function initChatSearch(thread, history) {
  const byId = (id) => document.getElementById(id);
  const form = byId("chat-search");
  const toggle = byId("chat-search-button");
  const input = byId("chat-query");
  const count = byId("chat-match-count");
  const previous = byId("chat-match-previous");
  const next = byId("chat-match-next");
  let matches = [];
  let index = 0;
  let refreshTimer;
  let outlined;

  function showMatch(scroll) {
    CSS.highlights?.delete("chat-match");
    outlined?.classList.remove("chat-match-current");
    const range = matches[index];
    const label = range ? (index + 1) + " of " + matches.length : input.value.trim() ? "No matches" : "";
    if (count.textContent !== label) count.textContent = label;
    previous.disabled = next.disabled = matches.length < 2;
    if (!range) return;

    const element = range.startContainer.parentElement;
    if (scroll) {
      for (let parent = element; parent !== history; parent = parent.parentElement) {
        if (parent.matches("details:not([open])")) parent.querySelector(":scope > summary").click();
        if (parent.matches(".card-body[hidden]")) parent.previousElementSibling.click();
      }
      const rect = range.getBoundingClientRect();
      thread.scrollTop += rect.top - thread.getBoundingClientRect().top - (thread.clientHeight - rect.height) / 2;
      const scroller = element.closest("pre, .diff-scroll, .markdown-table");
      if (scroller) {
        const bounds = scroller.getBoundingClientRect();
        if (rect.left < bounds.left || rect.right > bounds.right) scroller.scrollLeft += rect.left - bounds.left;
      }
    }
    if (CSS.highlights) CSS.highlights.set("chat-match", new Highlight(range));
    else {
      outlined = element.closest(textBlock) ?? element;
      outlined.classList.add("chat-match-current");
    }
  }

  function refresh(reset) {
    clearTimeout(refreshTimer);
    refreshTimer = undefined;
    const query = input.value.trim();
    matches = query ? findMatches(history, query) : [];
    index = reset ? 0 : Math.min(index, Math.max(0, matches.length - 1));
    showMatch(reset);
  }

  function move(step) {
    if (refreshTimer) refresh(false);
    if (!matches.length) return;
    index = (index + step + matches.length) % matches.length;
    showMatch(true);
  }

  const observer = new MutationObserver(() => {
    if (input.value.trim() && !refreshTimer) refreshTimer = setTimeout(() => refresh(false), 160);
  });

  let fade = 0;

  function close(restoreFocus = false) {
    observer.disconnect();
    toggle.ariaExpanded = "false";
    input.value = "";
    refresh(true);
    if (restoreFocus) {
      const target = toggle.closest("[hidden], dialog:not([open])") ? byId("panel-button") : toggle;
      target.focus();
    }
    if (form.hidden) return;
    const token = ++fade;
    form.getAnimations().forEach((animation) => animation.cancel());
    form.animate(
      [{opacity: 1, transform: "none"}, {opacity: 0, transform: "translateY(-8px)"}],
      {duration: 150, easing: "ease-in", fill: "forwards"}
    ).finished.then(() => {
      if (token === fade && !form.hidden) form.hidden = true;
    }, () => {});
  }

  toggle.addEventListener("click", () => {
    if (!form.hidden) {
      close(true);
      return;
    }
    toggle.closest("dialog[open]")?.close();
    fade++;
    form.getAnimations().forEach((animation) => animation.cancel());
    form.hidden = false;
    form.animate(
      [{opacity: 0, transform: "translateY(-8px)"}, {opacity: 1, transform: "none"}],
      {duration: 160, easing: "ease-out"}
    );
    toggle.ariaExpanded = "true";
    observer.observe(history, {childList: true, characterData: true, subtree: true});
    input.focus();
  });
  input.addEventListener("input", (event) => { if (!event.isComposing) refresh(true); });
  form.addEventListener("submit", (event) => { event.preventDefault(); move(1); });
  form.addEventListener("keydown", (event) => {
    if (event.isComposing) return;
    if (event.key === "Escape") {
      event.preventDefault();
      close(true);
    } else if (event.key === "Enter" && event.shiftKey && event.target === input) {
      event.preventDefault();
      move(-1);
    }
  });
  previous.addEventListener("click", () => move(-1));
  next.addEventListener("click", () => move(1));
  byId("chat-search-close").addEventListener("click", () => close(true));
  return {close, hasMatch: () => matches.length > 0};
}
