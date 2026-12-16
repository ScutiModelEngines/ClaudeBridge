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
// `queue` is only given while a turn runs: true waits for its end, false goes into it.
export const sendMessage = (id, text, attachments = [], queue) => request(session(id) + "/message", "POST", {text, attachments, queue});
export const unqueue = (id, item) => request(session(id) + "/waiting/" + encodeURIComponent(item), "DELETE");
export const retryMessage = (id, messageId) => request(session(id) + "/retry", "POST", {message_id: messageId});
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
export const restartBridge = () => request("restart", "POST");
export const updateStatus = () => request("update");
export const applyUpdate = () => request("update", "POST");
export const updateLog = () => request("update/log");
export const testRoute = (provider, model) => request("test", "POST", model ? {provider, model} : {provider});
export const pickFolder =(start) => request("folder", "POST", {start});
export const putSettings = (fields) => request("settings", "PUT", fields);
export const listMcp = () => request("mcp");
export const setMcp = (id, enabled) => request("mcp/" + encodeURIComponent(id), "PUT", {enabled});
export const listConnections = () => request("connections");
export const saveConnection = (id, fields) => request("connections/" + encodeURIComponent(id), "PUT", fields);
export const deleteConnection = (id) => request("connections/" + encodeURIComponent(id), "DELETE");
export const listModels = (id) => request("connections/" + encodeURIComponent(id) + "/models");
export const codexLogin = () => request("connections/codex/login", "POST");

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

export const getWorkflow = (id) => request(session(id) + "/workflow");
export const changeWorkflow = (id, fields) => request(session(id) + "/workflow", "POST", fields);

export const getInsights = () => request("insights");
export const getDiagnostics = () => request("diagnostics");
