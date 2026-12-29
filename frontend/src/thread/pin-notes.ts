import { reactive } from "vue";

export interface PinData {
  note?: string;
}

export type PinMap = Record<string, PinData>;

const PREFIX = "bridge-pins:";

export const pinStorageKey = (sessionId: string): string => PREFIX + sessionId;

/** Pins are private to this device only when the page is served from this computer. */
export function pinsPersist(hostname: string = location.hostname): boolean {
  return hostname === "localhost" || hostname === "127.0.0.1" || hostname === "[::1]";
}

// A shared bridge cannot tell who is who: pins stay for this page session only.
const memory = new Map<string, PinMap>();

/** Reads the saved pins; the older format was a plain list of message ids. */
export function parsePins(raw: string | null): PinMap {
  if (!raw) return {};
  let data: unknown;
  try { data = JSON.parse(raw); } catch { return {}; }
  const pins: PinMap = {};
  if (Array.isArray(data)) {
    for (const id of data) if (typeof id === "string" && id) pins[id] = {};
    return pins;
  }
  if (!data || typeof data !== "object") return {};
  for (const [id, value] of Object.entries(data)) {
    if (!id || !value || typeof value !== "object") continue;
    const note = (value as { note?: unknown }).note;
    pins[id] = typeof note === "string" && note.trim() ? { note } : {};
  }
  return pins;
}

function serialize(pins: PinMap): PinMap {
  const out: PinMap = {};
  for (const [id, pin] of Object.entries(pins)) out[id] = pin.note && pin.note.trim() ? { note: pin.note } : {};
  return out;
}

export function readPins(sessionId: string): PinMap {
  if (!pinsPersist()) return { ...(memory.get(sessionId) ?? {}) };
  try { return parsePins(localStorage.getItem(pinStorageKey(sessionId))); } catch { return {}; }
}

export function writePins(sessionId: string, pins: PinMap): void {
  const data = serialize(pins);
  if (!pinsPersist()) {
    memory.set(sessionId, data);
    return;
  }
  const key = pinStorageKey(sessionId);
  if (!Object.keys(data).length) localStorage.removeItem(key);
  else localStorage.setItem(key, JSON.stringify(data));
}

export const hasNote = (pin: PinData | undefined): boolean =>
  !!pin && typeof pin.note === "string" && pin.note.trim() !== "";

/** Unpinning a reply that carries a note asks first. */
export function needsUnpinConfirm(pins: PinMap, id: string): boolean {
  return !!pins[id] && hasNote(pins[id]);
}

export function togglePin(pins: PinMap, id: string): PinMap {
  const next: PinMap = { ...pins };
  if (next[id]) delete next[id];
  else next[id] = {};
  return next;
}

/** A note belongs to its pin: an empty note leaves the pin in place. Blank notes count as no note. */
export function setPinNote(pins: PinMap, id: string, note: string): PinMap {
  if (!pins[id]) return pins;
  const next: PinMap = { ...pins };
  next[id] = note.length ? { note } : {};
  return next;
}

export function removePin(pins: PinMap, id: string): PinMap {
  if (!pins[id]) return pins;
  const next: PinMap = { ...pins };
  delete next[id];
  return next;
}

interface PinStore {
  sessions: Record<string, PinMap>;
  unsaved: Record<string, boolean>;
}

const store = reactive<PinStore>({ sessions: {}, unsaved: {} });
// What we last wrote, so a change by another tab or a test is noticed.
const written = new Map<string, string | null>();

function stored(sessionId: string): string | null {
  if (!pinsPersist()) return null;
  try { return localStorage.getItem(pinStorageKey(sessionId)); } catch { return null; }
}

/** The pins of one chat, shared by its messages and its pin list. */
export function pinsFor(sessionId: string | null): PinMap {
  if (!sessionId) return {};
  if (Object.prototype.hasOwnProperty.call(store.sessions, sessionId)
    && (!pinsPersist() || stored(sessionId) === written.get(sessionId))) return store.sessions[sessionId];
  const pins = readPins(sessionId);
  store.sessions[sessionId] = pins;
  written.set(sessionId, stored(sessionId));
  return pins;
}

function commit(sessionId: string, next: PinMap): boolean {
  store.sessions[sessionId] = next;
  try {
    writePins(sessionId, next);
    written.set(sessionId, stored(sessionId));
    store.unsaved[sessionId] = false;
    return true;
  } catch {
    // The change stays on screen, marked unsaved until a retry succeeds.
    store.unsaved[sessionId] = true;
    return false;
  }
}

export function isPinned(sessionId: string | null, id: string | undefined): boolean {
  return !!id && !!pinsFor(sessionId)[id];
}

export function pinNote(sessionId: string | null, id: string | undefined): string {
  return (id && pinsFor(sessionId)[id]?.note) || "";
}

export function togglePinned(sessionId: string | null, id: string): boolean {
  if (!sessionId || !id) return false;
  const next = togglePin(pinsFor(sessionId), id);
  commit(sessionId, next);
  return !!next[id];
}

export function writePinNote(sessionId: string | null, id: string, note: string): void {
  if (!sessionId || !id) return;
  const pins = pinsFor(sessionId);
  if (!pins[id]) return;
  commit(sessionId, setPinNote(pins, id, note));
}

export function unpin(sessionId: string | null, id: string): void {
  if (!sessionId || !id) return;
  commit(sessionId, removePin(pinsFor(sessionId), id));
}

export function pinsUnsaved(sessionId: string | null): boolean {
  return !!sessionId && store.unsaved[sessionId] === true;
}

export function retryPinSave(sessionId: string | null): boolean {
  if (!sessionId) return false;
  try {
    writePins(sessionId, pinsFor(sessionId));
    written.set(sessionId, stored(sessionId));
    store.unsaved[sessionId] = false;
    return true;
  } catch {
    store.unsaved[sessionId] = true;
    return false;
  }
}

/** Pinned ids that no longer exist in the chat (a rewind removed the reply). They never attach to another turn. */
export function unavailablePinIds(pins: PinMap, presentIds: ReadonlySet<string>): string[] {
  return Object.keys(pins).filter((id) => !presentIds.has(id));
}
