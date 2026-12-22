import { reactive } from "vue";
import type { Attachment, Event, ProviderRow, SessionFields, SessionRow, Transport } from "../api/types";
import type { SessionState, Store, StoreState } from "./types";
import { canSend, dispatchEvent, eventStart, type PermissionRequest, type SessionMessage, type StoreCtx } from "./store-events";

export { canSend };

const metaFields = ["title", "cwd", "provider", "model", "effort", "permission_mode", "claude_session_id", "auto", "auto_compact", "project", "metrics", "checkpoint"] as const;

function attachmentPayload(files: Attachment[]): Attachment[] {
  return files.map(({name, type, data, text: body}) => data ? {name, type, data} : {name, text: body});
}

function newSession(): SessionState {
  return {
    meta: Object.fromEntries(metaFields.map((key) => [key, key === "claude_session_id" ? null : ""])) as SessionState["meta"],
    status: "idle", messages: [], waiting: [], todos: [], backgroundTasks: 0, historyRevision: 0,
    route: null, // FreeRouter: the source and model answering the running turn
    worked: [], // FreeRouter: every source and model that answered in this turn, in first-answer order
    speed: null, // the model of the last finished response and its output tokens per second
    usage: {cost_usd: 0, last_cost_usd: null, duration_s: 0},
    context: {used: 0, window: 0, percent: 0, categories: [], compacted_at: null},
    notice: null, pendingPermission: null, permissionQueue: [], permissionPage: 0
  };
}

export function createStore(transport: Transport): Store {
  const api = transport;
  const state = reactive<StoreState>({sessions: [], providers: [], activeId: null, panelOpen: false, byId: Object.create(null)});
  const subscribers = new Set<(state: StoreState) => void>();
  const cursors = new Map<string, number>();
  const permissions = new Map<string, Map<string, PermissionRequest>>();
  const sending = new Set<string>();
  let stopEvents: (() => void) | undefined;
  let providerRequest: Promise<ProviderRow[]> | undefined;
  let localId = 0;

  function notify() {
    for (const subscriber of subscribers) subscriber(state);
  }
  function session(id: string): SessionState {
    state.byId[id] ??= newSession();
    return state.byId[id];
  }

  function syncMeta(target: SessionState, data: Partial<SessionRow>) {
    const meta = target.meta as unknown as Record<string, unknown>;
    const row = data as unknown as Record<string, unknown>;
    for (const key of metaFields) {
      if (row[key] !== undefined) meta[key] = row[key];
    }
    if (data.display_date !== undefined) target.displayDate = data.display_date;
    if (data.branch !== undefined) target.meta.branch = data.branch;
  }

  function syncRow(data: Partial<SessionRow> & {id: string}) {
    const index = state.sessions.findIndex(({id}) => id === data.id);
    if (index === -1) state.sessions.unshift(data as SessionRow);
    else state.sessions[index] = {...state.sessions[index], ...data};
  }

  // Keep the clock with its session. A replayed status can correct the list snapshot's estimated start.
  function syncStatus(target: SessionState, status: string, startedAt?: number | null) {
    target.status = status;
    target.startedAt = canSend(status) ? null : eventStart(startedAt) ?? target.startedAt ?? Date.now();
  }

  function snapshot(data: SessionRow) {
    const target = session(data.id);
    syncMeta(target, data);
    if (data.state != null) syncStatus(target, data.state);
    if (data.background_tasks != null) target.backgroundTasks = data.background_tasks;
    target.usage.cost_usd = data.cost_usd ?? target.usage.cost_usd;
    syncRow(data);
  }

  // Every request waiting for an answer, in order; permissionPage picks the one the card shows.
  function syncPermissions(target: SessionState, id: string) {
    const queue = [...(permissions.get(id)?.values() ?? [])];
    target.permissionQueue = queue;
    target.permissionPage = Math.min(target.permissionPage ?? 0, Math.max(0, queue.length - 1));
    target.pendingPermission = queue[target.permissionPage] ?? null;
  }

  function endLoading(target: SessionState) {
    if (!target.loading) return;
    target.loading = false;
    notify();
  }
  function select(id: string | null) {
    if (id === state.activeId && (id === null || session(id).connection !== "closed")) return;
    stopEvents?.();
    stopEvents = undefined;
    state.activeId = id;
    if (id !== null) {
      const target = session(id);
      target.connection = "connecting";
      // A saved conversation that has sent nothing yet: the thread shows a skeleton until its history arrives.
      target.loading = Boolean(target.meta.claude_session_id) && !cursors.has(id);
      if (target.loading) setTimeout(() => endLoading(target), 15000); // never a skeleton for good
      stopEvents = api.openEvents(id, cursors.get(id), dispatch, (connection) => {
        if (state.activeId !== id || state.byId[id] !== target) return;
        target.connection = connection;
        if (connection === "closed") target.loading = false;
        notify();
      });
    }
    notify();
  }
  const ctx: StoreCtx = {state, session, syncMeta, syncStatus, syncRow, snapshot, select, syncPermissions, cursors, permissions, notify, endLoading};

  function dispatch(event: Event) {
    dispatchEvent(event, ctx);
  }

  const actions: Store["actions"] = {
    async send(text: string, files: Attachment[] = []): Promise<boolean> {
      const id = state.activeId;
      if (id === null || sending.has(id) || !text.trim()) return false;
      const target = session(id);
      if (!canSend(target.status) || target.pendingPermission) return false;
      sending.add(id);
      const messages = target.messages;
      target.starting = target.status !== "idle";
      // Show the user turn immediately and reconcile it with the streamed message.
      const sentAt = Date.now() / 1000;
      const message: SessionMessage = {message_id: `local-${++localId}`, role: "user", local: true, sent_at: sentAt,
        blocks: [{type: "text", text: text + (files.length ? "\n\n[Attached: " + files.map((file) => file.name).join(", ") + "]" : "")},
          ...files.map((file) => ({type: "attachment", name: file.name, media_type: file.type ?? "text/plain",
            ...(file.data !== undefined ? {data: file.data} : {text: file.text ?? ""})}))]};
      if (target.starting) target.startingAt = sentAt * 1000;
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
    async add(text: string, files: Attachment[] = [], queue = false): Promise<void> {
      const id = state.activeId;
      if (id === null || !text.trim()) return;
      // No `sending` guard: a message typed while another send is on its way must not be lost.
      await api.sendMessage(id, text, attachmentPayload(files), queue);
    },
    unqueue(itemId: string) {
      if (state.activeId !== null) return api.unqueue(state.activeId, itemId);
    },
    steer(itemId: string) {
      if (state.activeId !== null) return api.steer(state.activeId, itemId);
    },
    // Rewinds the conversation to before a request; the events redraw the thread and the text goes back in the box.
    async retry(messageId: string): Promise<{text: string} | null> {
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
    async edit(messageId: string, text: string, files: Attachment[] = []): Promise<boolean> {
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
    async answerPermission(requestId: string, behavior: string, applySuggestion?: boolean): Promise<void> {
      const id = state.activeId;
      if (id === null) return;
      const target = session(id);
      const pending = permissions.get(id);
      const request = pending?.get(requestId);
      const before = target.status;
      if (request && pending) {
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
        if (request && pending) {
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
    setPermissionPage(page: number) {
      const target = state.activeId === null ? null : session(state.activeId);
      if (!target || !target.permissionQueue.length) return;
      target.permissionPage = Math.min(Math.max(0, page), target.permissionQueue.length - 1);
      target.pendingPermission = target.permissionQueue[target.permissionPage];
      notify();
    },
    select,
    loadProviders({refresh = false} = {}): Promise<ProviderRow[]> {
      if (!refresh && providerRequest) return providerRequest;
      const request: Promise<ProviderRow[]> = api.listProviders().then((providers) => {
        if (providerRequest !== request) return providerRequest ?? state.providers;
        state.providers = providers;
        notify();
        return providers;
      }, (error: unknown) => {
        if (providerRequest !== request && providerRequest) return providerRequest;
        if (providerRequest === request) providerRequest = undefined;
        throw error;
      });
      providerRequest = request;
      return request;
    },
    async createSession(fields: SessionFields): Promise<SessionRow> {
      const created = await api.createSession(fields);
      snapshot(created);
      select(created.id);
      return created;
    },
    async closeSession(id: string): Promise<void> {
      await api.deleteSession(id);
      const wasActive = state.activeId === id;
      dispatch({type: "ui:remove", session_id: id});
      if (wasActive) select(state.sessions[0]?.id ?? null);
    },
    setPanelOpen(open: boolean) {
      if (state.panelOpen === open) return;
      state.panelOpen = open;
      notify();
    },
    // The bridge opens the Windows folder dialog; the session restarts in the chosen folder.
    async setFolder(): Promise<void> {
      const id = state.activeId;
      if (id === null) return;
      const {path} = await api.pickFolder(state.byId[id].meta.cwd ?? "");
      if (!path) return;
      snapshot(await api.patchSession(id, {cwd: path}));
      notify();
    },
    async setAutoCompact(percent: number): Promise<void> {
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
