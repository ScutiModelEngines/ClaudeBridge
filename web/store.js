import * as live from "./api.js";

let transport = live;
export function configureTransport(next) {
  transport = next;
}

const metaFields = ["title", "cwd", "provider", "model", "effort", "permission_mode", "claude_session_id", "auto", "auto_compact", "project", "metrics", "checkpoint"];
export const canSend = (status) => ["idle", "stopped", "error"].includes(status);
const eventStart = (seconds) => Number.isFinite(seconds) ? seconds * 1000 : undefined;
const attachmentPayload = (files) => files.map(({name, type, data, text: body}) => data ? {name, type, data} : {name, text: body});
// One entry per source and model; its rate is the average of the answers that had one.
export const addAnswer = (worked, route, rate) => {
  const at = worked.findIndex((each) => each.source === route.source && each.model === route.model);
  const old = at >= 0 ? worked[at] : {...route, tokens_per_s: null, samples: 0};
  const entry = Number.isFinite(rate) && rate > 0
    ? {...old, samples: old.samples + 1, tokens_per_s: Math.round(10 * ((old.tokens_per_s ?? 0) * old.samples + rate) / (old.samples + 1)) / 10}
    : old;
  return at >= 0 ? worked.map((each, index) => index === at ? entry : each) : [...worked, entry];
};
const newSession = () => ({
  meta: Object.fromEntries(metaFields.map((key) => [key, key === "claude_session_id" ? null : ""])),
  status: "idle", messages: [], waiting: [], todos: [], backgroundTasks: 0, historyRevision: 0,
  route: null, // FreeRouter: the source and model answering the running turn
  worked: [], // FreeRouter: every source and model that answered in this turn, in first-answer order
  speed: null, // the model of the last finished response and its output tokens per second
  usage: {cost_usd: 0, last_cost_usd: null, duration_s: 0},
  context: {used: 0, window: 0, percent: 0, categories: [], compacted_at: null},
  notice: null, pendingPermission: null, permissionQueue: [], permissionPage: 0
});
const historyEvents = new Set(["rewind", "text_delta", "thinking_delta", "message", "tool_use", "tool_result", "media", "usage"]);

// Adds the blocks of one line to the blocks a message already has. Positions stay as they are (streamed text sits at
// its block index, the tool blocks it lacks are holes): a block equal to one already there replaces it, a tool call
// with the same id replaces its call, any other fills the first hole or goes at the end.
function mergeBlocks(have = [], incoming = []) {
  const blocks = have.slice();
  for (const block of incoming) {
    if (!block || (block.type !== "tool_use" && !(block.text ?? block.thinking))) continue;
    let at = blocks.findIndex((known) => known && known.type === block.type
      && (block.type === "tool_use" ? known.id === block.id : (known.text ?? known.thinking) === (block.text ?? block.thinking)));
    if (at < 0 && block.type !== "tool_use") {
      // Streamed text that is still shorter than the finished block (or the reverse) is the same block.
      at = blocks.findIndex((known) => known && known.type === block.type
        && ((block.text ?? block.thinking ?? "").startsWith(known.text ?? known.thinking ?? "\u0000")
          || (known.text ?? known.thinking ?? "").startsWith(block.text ?? block.thinking ?? "\u0000")));
    }
    if (at < 0) {
      at = Array.from(blocks, (known) => known).findIndex((known) => !known);
      if (at < 0) at = blocks.length;
    }
    blocks[at] = block;
  }
  return blocks;
}

export function createStore() {
  const api = transport;
  const state = {sessions: [], providers: [], activeId: null, panelOpen: false, byId: Object.create(null)};
  const subscribers = new Set();
  const cursors = new Map();
  const permissions = new Map();
  // Every request waiting for an answer, in order; permissionPage picks the one the card shows.
  function syncPermissions(target, id) {
    const queue = [...(permissions.get(id)?.values() ?? [])];
    target.permissionQueue = queue;
    target.permissionPage = Math.min(target.permissionPage ?? 0, Math.max(0, queue.length - 1));
    target.pendingPermission = queue[target.permissionPage] ?? null;
  }
  const sending = new Set();
  let stopEvents;
  let providerRequest;
  let localId = 0;

  function notify() {
    for (const subscriber of subscribers) subscriber(state);
  }

  function session(id) {
    return state.byId[id] ??= newSession();
  }

  function syncMeta(target, data) {
    for (const key of metaFields) {
      if (data[key] !== undefined) target.meta[key] = data[key];
    }
    if (data.display_date !== undefined) target.displayDate = data.display_date;
    if (data.branch !== undefined) target.meta.branch = data.branch;
  }

  function syncRow(data) {
    const index = state.sessions.findIndex(({id}) => id === data.id);
    if (index === -1) state.sessions.unshift(data);
    else state.sessions[index] = {...state.sessions[index], ...data};
  }

  // Keep the clock with its session. A replayed status can correct the list snapshot's estimated start.
  function syncStatus(target, status, startedAt) {
    target.status = status;
    target.startedAt = canSend(status) ? null : eventStart(startedAt) ?? target.startedAt ?? Date.now();
  }

  function snapshot(data) {
    const target = session(data.id);
    syncMeta(target, data);
    if (data.state != null) syncStatus(target, data.state);
    if (data.background_tasks != null) target.backgroundTasks = data.background_tasks;
    target.usage.cost_usd = data.cost_usd ?? target.usage.cost_usd;
    syncRow(data);
  }

  function select(id) {
    if (id === state.activeId && (id === null || session(id).connection !== "closed")) return;
    stopEvents?.();
    stopEvents = undefined;
    state.activeId = id;
    if (id !== null) {
      const target = session(id);
      target.connection = "connecting";
      stopEvents = api.openEvents(id, cursors.get(id), dispatch, (connection) => {
        if (state.activeId !== id || state.byId[id] !== target) return;
        target.connection = connection;
        notify();
      });
    }
    notify();
  }

  function dispatch(event) {
    const {session_id: id, seq, type, ...data} = event;
    if (type === "ui:sessions") {
      for (const item of [...data.sessions].reverse()) snapshot(item);
      notify();
      return;
    }
    if (type === "ui:session") {
      snapshot(data.session);
      notify();
      return;
    }
    if (type === "ui:remove") {
      state.sessions = state.sessions.filter((row) => row.id !== id);
      if (state.activeId === id) select(null);
      delete state.byId[id];
      cursors.delete(id);
      permissions.delete(id);
      notify();
      return;
    }
    if (id == null) return;
    const target = session(id);
    if (type === "ui:dismiss") {
      target.notice = null;
      notify();
      return;
    }
    if (!Number.isInteger(seq) || seq <= (cursors.get(id) ?? -1)) return;
    cursors.set(id, seq);
    if (historyEvents.has(type) || (type === "session" && data.display_date !== undefined)) target.historyRevision++;
    switch (type) {
      case "session":
        syncMeta(target, data);
        syncRow({id, ...target.meta});
        break;
      case "status":
        if (canSend(target.status) && !canSend(data.state)) {
          target.route = null; // a new turn starts its own list
          target.worked = [];
          target.speed = null;
        }
        syncStatus(target, data.state, data.started_at);
        if (!["requesting", "streaming", "waiting_permission"].includes(data.state)) {
          permissions.delete(id);
          syncPermissions(target, id);
        }
        syncRow({id, state: data.state});
        break;
      case "text_delta":
      case "thinking_delta": {
        const index = target.messages.findLastIndex((message) => message.message_id === data.message_id);
        const message = target.messages[index] ?? {message_id: data.message_id, role: "assistant", blocks: []};
        const blocks = message.blocks.slice();
        const key = type === "text_delta" ? "text" : "thinking";
        blocks[data.block] = {type: key, [key]: (blocks[data.block]?.[key] ?? "") + data.text};
        target.messages[index < 0 ? target.messages.length : index] = {...message, blocks, partial: true};
        break;
      }
      case "message": {
        const index = target.messages.findLastIndex((message) => message.message_id === data.message_id);
        const lastUser = target.messages.findLastIndex((message) => message.role === "user");
        const local = target.messages[lastUser];
        const echoesLocal = local?.local && data.role === "user" && data.blocks?.length === local.blocks.length
          && data.blocks[0].text === local.blocks[0].text;
        // Claude Code sends one line per content block of an assistant message, all with the same id. They add up,
        // as they do when a saved conversation is read back; a later line must not wipe the blocks before it.
        const merged = index >= 0 && data.role === "assistant" ? {...data, blocks: mergeBlocks(target.messages[index].blocks, data.blocks)} : data;
        target.messages[index >= 0 ? index : echoesLocal ? lastUser : target.messages.length] = merged;
        break;
      }
      case "waiting":
        target.waiting = data.items;
        break;
      case "rewind": {
        const index = target.messages.findIndex((message) => message.message_id === data.message_id);
        if (index >= 0) target.messages.length = index;
        // Tool calls of the dropped turn belong to no message now: forget them, or they show as a loose fold.
        if (target.tools) {
          const kept = new Set(target.messages.flatMap((message) => (message.blocks ?? [])
            .map((block) => block?.id ?? block?.tool_use_id)));
          for (const key of [...target.tools.keys()]) if (!kept.has(key)) target.tools.delete(key);
        }
        break;
      }
      case "tool_use":
      case "tool_result": {
        const tools = target.tools ??= new Map();
        const key = data.tool_use_id;
        const previous = tools.get(key);
        const started = eventStart(data.started_at) ?? previous?.started ?? Date.now();
        tools.set(key, {...previous, ...data, started, ...(type === "tool_result" ? {complete: true} : {})});
        break;
      }
      case "media": {
        const {tool_use_id: key, file, name} = data;
        if (typeof key !== "string" || typeof file !== "string" || !file || /[/\\]/.test(file)) break;
        const tools = target.tools ??= new Map();
        const previous = tools.get(key);
        // Replace the record so the tool-card cache sees the media event as an update.
        if (previous?.media?.file !== file) {
          tools.set(key, {...previous, name: previous?.name ?? name, complete: true, media: {file}});
        }
        break;
      }
      case "permission_request": {
        if (!permissions.has(id)) permissions.set(id, new Map());
        const pending = permissions.get(id);
        pending.set(data.request_id, data);
        syncPermissions(target, id);
        target.permissionResult = null;
        break;
      }
      case "permission_resolved": {
        const pending = permissions.get(id);
        const resolved = pending?.get(data.request_id);
        pending?.delete(data.request_id);
        syncPermissions(target, id);
        if (resolved) target.permissionResult = {...data, name: resolved.name};
        break;
      }
      case "todos":
        target.todos = data.items;
        break;
      case "route": {
        const route = data.source && data.model ? {source: data.source, model: data.model} : null;
        if (!data.answered) target.route = route;
        else if (route) target.worked = addAnswer(target.worked, route, data.tokens_per_s);
        break;
      }
      case "speed":
        target.speed = {model: data.model, tokens_per_s: data.tokens_per_s};
        break;
      case "background":
        target.backgroundTasks = data.count;
        syncRow({id, background_tasks: data.count});
        break;
      case "usage":
        Object.assign(target.usage, data);
        syncRow({id, cost_usd: data.cost_usd});
        if (data.finished_at != null) {
          // The turn's closing line goes under its last answer: the last message that is not only tool calls.
          const lastUser = target.messages.findLastIndex((message) => message.role === "user");
          const answered = target.messages.findLastIndex((message, at) => at > lastUser && message.role === "assistant"
            && message.blocks?.some((block) => block?.type === "text"));
          if (answered >= 0) target.messages[answered] = {...target.messages[answered], done: {
            duration_s: data.duration_s, finished_at: data.finished_at, provider: data.provider, model: data.model,
            worked: target.worked, speeds: data.speeds || []}};
          target.route = null; // the next turn shows its own routes
          target.worked = [];
          target.speed = null;
        }
        break;
      case "context":
        Object.assign(target.context, {instructions: undefined, memory_files: undefined}, data);
        break;
      case "notice":
      case "error":
        target.notice = {...data, type};
        break;
    }
    notify();
  }

  const actions = {
    async send(text, files = []) {
      const id = state.activeId;
      if (id === null || sending.has(id) || !text.trim()) return false;
      const target = session(id);
      if (!canSend(target.status) || target.pendingPermission) return false;
      sending.add(id);
      // The first request of a new conversation names the tab, unless the user already did.
      const folder = (target.meta.cwd ?? "").split(/[\\/]/).filter(Boolean).pop() ?? "";
      if (!target.meta.claude_session_id && !target.messages.some((entry) => entry.role === "user")
          && [folder, "New session", ""].includes(target.meta.title) && !text.trimStart().startsWith("/")) {
        // The name comes from the first line with words in it: code fences, quote marks and list dashes do not count.
        const line = (text.split(/\r?\n/).filter((row) => !/^\s*```/.test(row)).map((row) => row.replace(/^[\s`>#*_-]+|[\s`*_]+$/g, "").replace(/\s+/g, " ")).find((row) => /[\p{L}\p{N}]/u.test(row)) ?? "");
        const title = line.length > 40 ? line.slice(0, 39).trimEnd() + "…" : line;
        if (title) {
          target.meta.title = title;
          syncRow({id, title});
          api.patchSession(id, {title}).catch(() => {});
        }
      }
      target.starting = target.status !== "idle";
      // Show the user turn immediately and reconcile it with the streamed message.
      const message = {message_id: `local-${++localId}`, role: "user", local: true, sent_at: Date.now() / 1000,
        blocks: [{type: "text", text: text + (files.length ? "\n\n[Attached: " + files.map((file) => file.name).join(", ") + "]" : "")},
          ...files.map((file) => ({type: "attachment", name: file.name, media_type: file.type ?? "text/plain",
            ...(file.data !== undefined ? {data: file.data} : {text: file.text ?? ""})}))]};
      if (target.starting) target.startingAt = message.sent_at * 1000;
      target.messages.push(message);
      target.historyRevision++;
      notify();
      try {
        await api.sendMessage(id, text, attachmentPayload(files));
      } catch (error) {
        const index = target.messages.indexOf(message);
        if (index >= 0) {
          target.messages.splice(index, 1);
          target.historyRevision++;
        }
        throw error;
      } finally {
        target.starting = false;
        target.startingAt = null;
        sending.delete(id);
        notify();
      }
      return true;
    },
    // A message typed while a turn runs. The "waiting" and "message" events show it.
    async add(text, files = [], queue = false) {
      const id = state.activeId;
      if (id === null || !text.trim()) return;
      // No `sending` guard: a message typed while another send is on its way must not be lost.
      await api.sendMessage(id, text, attachmentPayload(files), queue);
    },
    unqueue(itemId) {
      if (state.activeId !== null) return api.unqueue(state.activeId, itemId);
    },
    steer(itemId) {
      if (state.activeId !== null) return api.steer(state.activeId, itemId);
    },
    // Rewinds the conversation to before a request; the events redraw the thread and the text goes back in the box.
    async retry(messageId) {
      const id = state.activeId;
      if (id === null || sending.has(id)) return null;
      const target = session(id);
      if (!canSend(target.status) || target.pendingPermission) return null;
      sending.add(id);
      try {
        return await api.rewindMessage(id, messageId);
      } finally {
        sending.delete(id);
      }
    },
    // Rewinds to before a request and sends an edited copy in its place; the old request and its reply are dropped.
    async edit(messageId, text, files = []) {
      const id = state.activeId;
      if (id === null || sending.has(id)) return false;
      const target = session(id);
      if (!canSend(target.status) || target.pendingPermission) return false;
      sending.add(id);
      try {
        await api.editMessage(id, messageId, text, attachmentPayload(files));
        return true;
      } finally {
        sending.delete(id);
      }
    },
    stop() {
      if (state.activeId !== null) return api.stop(state.activeId);
    },
    // Answers at once on screen and tells the server meanwhile; a failed answer brings the request back.
    async answerPermission(requestId, behavior, applySuggestion) {
      const id = state.activeId;
      if (id === null) return;
      const target = session(id);
      const pending = permissions.get(id);
      const request = pending?.get(requestId);
      const before = target.status;
      if (request) {
        pending.delete(requestId);
        syncPermissions(target, id);
        target.permissionResult = {request_id: requestId, behavior, name: request.name};
        if (!target.pendingPermission && before === "waiting_permission") target.status = "streaming";
        syncRow({id, state: target.status});
        notify();
      }
      try {
        await api.answerPermission(id, requestId, behavior, applySuggestion);
      } catch (error) {
        if (request) {
          pending.set(requestId, request);
          syncPermissions(target, id);
          target.permissionPage = target.permissionQueue.indexOf(request);
          target.pendingPermission = request;
          target.permissionResult = null;
          target.status = before;
          syncRow({id, state: before});
          notify();
        }
        throw error;
      }
    },
    setPermissionPage(page) {
      const target = state.activeId === null ? null : session(state.activeId);
      if (!target || !target.permissionQueue.length) return;
      target.permissionPage = Math.min(Math.max(0, page), target.permissionQueue.length - 1);
      target.pendingPermission = target.permissionQueue[target.permissionPage];
      notify();
    },
    select,
    loadProviders({refresh = false} = {}) {
      if (!refresh && providerRequest) return providerRequest;
      const request = api.listProviders().then((providers) => {
        if (providerRequest !== request) return providerRequest ?? state.providers;
        state.providers = providers;
        notify();
        return providers;
      }, (error) => {
        if (providerRequest !== request && providerRequest) return providerRequest;
        if (providerRequest === request) providerRequest = undefined;
        throw error;
      });
      providerRequest = request;
      return request;
    },
    async createSession(fields) {
      const created = await api.createSession(fields);
      snapshot(created);
      select(created.id);
      return created;
    },
    async closeSession(id) {
      await api.deleteSession(id);
      const wasActive = state.activeId === id;
      dispatch({type: "ui:remove", session_id: id});
      if (wasActive) select(state.sessions[0]?.id ?? null);
    },
    setPanelOpen(open) {
      if (state.panelOpen === open) return;
      state.panelOpen = open;
      notify();
    },
    // The bridge opens the Windows folder dialog; the session restarts in the chosen folder.
    async setFolder() {
      const id = state.activeId;
      if (id === null) return;
      const {path} = await api.pickFolder(state.byId[id].meta.cwd ?? "");
      if (!path) return;
      snapshot(await api.patchSession(id, {cwd: path}));
      notify();
    },
    async setAutoCompact(percent) {
      const id = state.activeId;
      if (id === null) return;
      const updated = await api.patchSession(id, {auto_compact: percent});
      snapshot(updated);
      notify();
    }
  };

  return {
    state,
    subscribe(fn) {
      subscribers.add(fn);
      return () => subscribers.delete(fn);
    },
    dispatch,
    actions
  };
}
