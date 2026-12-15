async function request(path, method = "GET", payload) {
  const headers = {};
  if (method !== "GET") headers["X-Bridge-UI"] = "1";
  if (payload !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch("api/" + path, {
    method, headers, body: payload === undefined ? undefined : JSON.stringify(payload)
  });
  if (!response.ok) {
    const failure = await response.json().catch(() => null);
    throw new Error(failure?.error?.message || `Request failed (${response.status}).`);
  }
  if (response.status !== 204) return response.json();
}

const session = (id) => "sessions/" + encodeURIComponent(id);

export const listSessions = () => request("sessions");
export const createSession = (fields) => request("sessions", "POST", fields);
export const sendMessage = (id, text, attachments = []) => request(session(id) + "/message", "POST", {text, attachments});
export const stop = (id) => request(session(id) + "/stop", "POST");
export const answerPermission = (id, requestId, behavior, applySuggestion = false) =>
  request(session(id) + "/permission", "POST", {
    request_id: requestId, behavior, apply_suggestion: applySuggestion
  });
export const patchSession = (id, fields) => request(session(id), "PATCH", fields);
export const deleteSession = (id) => request(session(id), "DELETE");
export const listProviders = () => request("providers");
export const getSettings = () => request("settings");
export const listHistory = () => request("history");
export const deleteHistory = (id) => request("history/" + encodeURIComponent(id), "DELETE");
export const stopBridge = () => request("stop", "POST");
export const updateStatus = () => request("update");
export const applyUpdate = () => request("update", "POST");
export const updateLog = () => request("update/log");
export const testRoute = (provider, model) => request("test", "POST", model ? {provider, model} : {provider});
export const pickFolder =(start) => request("folder", "POST", {start});
export const putSettings = (fields) => request("settings", "PUT", fields);
export const listMcp = () => request("mcp");
export const setMcp = (id, enabled) => request("mcp/" + encodeURIComponent(id), "PUT", {enabled});
export const listKeys = () => request("keys");
export const putKey = (id, fields) => request("keys/" + encodeURIComponent(id), "PUT", fields);
export const deleteKey = (id) => request("keys/" + encodeURIComponent(id), "DELETE");

export function openEvents(sessionId, lastSeq, onEvent, onState) {
  // A new EventSource cannot set headers. Subsequent reconnects send Last-Event-ID.
  const resume = lastSeq == null ? "" : "?last=" + encodeURIComponent(lastSeq);
  const source = new EventSource("api/" + session(sessionId) + "/events" + resume);
  source.onopen = () => onState?.("open");
  source.onerror = () => onState?.(source.readyState === EventSource.CLOSED ? "closed" : "reconnecting");
  source.onmessage = ({data}) => {
    let event;
    try {
      event = JSON.parse(data);
    } catch {
      onState?.("invalid");
      return;
    }
    onEvent(event);
  };
  return () => source.close();
}
