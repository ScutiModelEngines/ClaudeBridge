async function request(path, method = "GET", payload) {
  const headers = {};
  if (method !== "GET") headers["X-Bridge-UI"] = "1";
  if (payload !== undefined) headers["Content-Type"] = "application/json";
  const response = await fetch("api/" + path, {
    method, headers, body: payload === undefined ? undefined : JSON.stringify(payload)
  });
  if (!response.ok) {
    const failure = await response.json().catch(() => null);
    throw Object.assign(new Error(failure?.error?.message || `Request failed (${response.status}).`), {status: response.status});
  }
  if (response.status !== 204) return response.json();
}

const session = (id) => "sessions/" + encodeURIComponent(id);

export const listSessions = () => request("sessions");
export const createSession = (fields) => request("sessions", "POST", fields);
// `queue` is only given while a turn runs: true waits for its end, false goes into it.
export const sendMessage = (id, text, attachments = [], queue) => request(session(id) + "/message", "POST", {text, attachments, queue});
export const unqueue = (id, item) => request(session(id) + "/waiting/" + encodeURIComponent(item), "DELETE");
export const steer = (id, item) => request(session(id) + "/waiting/" + encodeURIComponent(item) + "/steer", "POST");
export const rewindMessage = (id, messageId) => request(session(id) + "/rewind", "POST", {message_id: messageId});
export const editMessage = (id, messageId, text, attachments = []) =>
  request(session(id) + "/edit", "POST", {message_id: messageId, text, attachments});
export const stop = (id) => request(session(id) + "/stop", "POST");
export const answerPermission = (id, requestId, behavior, applySuggestion = false) =>
  request(session(id) + "/permission", "POST", {
    request_id: requestId, behavior, apply_suggestion: applySuggestion
  });
export const patchSession = (id, fields) => request(session(id), "PATCH", fields);
// A session the server no longer has is already closed: drop it from the UI instead of failing.
export const deleteSession = (id) => request(session(id), "DELETE").catch((error) => {
  if (error.status !== 404) throw error;
});
export const listProviders = () => request("providers");
export const listSkills = (cwd) => request("skills" + (cwd ? "?cwd=" + encodeURIComponent(cwd) : ""));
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
export const modelUpdates = (id, refresh = false) =>
  request("connections/" + encodeURIComponent(id) + "/updates" + (refresh ? "?refresh=1" : ""));
export const codexLogin = () => request("connections/codex/login", "POST");
export const claudeLogin = () => request("connections/claude/login", "POST");
export const getFreeModels = (includeDisabled = false) => request("freemodels" + (includeDisabled ? "?unavailable=1" : ""));
export const putFreeModelsAdmin = (email, password) => request("freemodels/admin", "PUT", {email, password});
export const enableFreeModelsRoute = (router, modelId) => request("freemodels/enable", "POST", {router, model_id: modelId});
export const putFreeModelsPinned = (id, pinned) => request("freemodels/pinned", "PUT", {id, pinned});
export const putFreeModelsEvidence = (evidence) => request("freemodels/evidence", "PUT", evidence);
export const previewFreeModelsImport = (router, csv, options = {}) =>
  request("freemodels/import/preview", "POST", {router, csv, ...options});
export const importFreeModels = (previewId) => request("freemodels/import", "POST", {preview_id: previewId});
export const previewFreeModelsBenchmark = (routes, maxRequests, timeoutSeconds, options = {}) =>
  request("freemodels/benchmark/preview", "POST", {
    routes, max_requests: maxRequests, timeout_seconds: timeoutSeconds, ...options
  });
export const startFreeModelsBenchmark = (previewId) => request("freemodels/benchmark", "POST", {preview_id: previewId});
export const getFreeModelsBenchmark = (id) => request("freemodels/benchmark/" + encodeURIComponent(id));
export const cancelFreeModelsBenchmark = (id) => request("freemodels/benchmark/" + encodeURIComponent(id), "DELETE");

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

export async function getQuota() {
  const response = await fetch("../quota", {cache: "no-store"});
  return response.ok ? response.json() : {windows: []};
}
