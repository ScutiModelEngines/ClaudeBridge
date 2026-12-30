import { API_BASE, request } from "./http";
import type { ProjectProfile, Transport, Event, Quota } from "./types";

function session(id: string): string {
  return "sessions/" + encodeURIComponent(id);
}

export const listSessions: Transport["listSessions"] = () => request("sessions");
export const createSession: Transport["createSession"] = (fields) => request("sessions", "POST", fields);
export const sendMessage: Transport["sendMessage"] = (id: string, text: string, attachments = [], queue?: boolean) =>
  request(`${session(id)}/message`, "POST", { text, attachments, queue });
export const unqueue: Transport["unqueue"] = (id: string, item: string) =>
  request(`${session(id)}/waiting/${encodeURIComponent(item)}`, "DELETE");
export const steer: Transport["steer"] = (id: string, item: string) =>
  request(`${session(id)}/waiting/${encodeURIComponent(item)}/steer`, "POST");
export const rewindMessage: Transport["rewindMessage"] = (id: string, messageId: string) =>
  request(`${session(id)}/rewind`, "POST", { message_id: messageId });
export const editMessage: Transport["editMessage"] = (id: string, messageId: string, text: string, attachments = []) =>
  request(`${session(id)}/edit`, "POST", { message_id: messageId, text, attachments });
export const stop: Transport["stop"] = (id: string) => request(`${session(id)}/stop`, "POST");
export const answerPermission: Transport["answerPermission"] = (id: string, requestId: string, behavior: string, applySuggestion = false) =>
  request(`${session(id)}/permission`, "POST", { request_id: requestId, behavior, apply_suggestion: applySuggestion });
export const patchSession: Transport["patchSession"] = (id: string, fields) => request(session(id), "PATCH", fields);
export const deleteSession: Transport["deleteSession"] = (id: string) => request<void>(session(id), "DELETE").catch((error) => {
  if (error.status !== 404) throw error;
});
export const listProviders: Transport["listProviders"] = () => request("providers");
export const listSkills: Transport["listSkills"] = (cwd?: string) =>
  request(`skills${cwd ? "?cwd=" + encodeURIComponent(cwd) : ""}`);
export const getSettings: Transport["getSettings"] = () => request("settings");
export const listHistory: Transport["listHistory"] = () => request("history");
export const deleteHistory: Transport["deleteHistory"] = (id: string) => request(`history/${encodeURIComponent(id)}`, "DELETE");
export const stopBridge: Transport["stopBridge"] = () => request("stop", "POST");
export const restartBridge: Transport["restartBridge"] = () => request("restart", "POST");
export const updateStatus: Transport["updateStatus"] = () => request("update");
export const applyUpdate: Transport["applyUpdate"] = () => request("update", "POST");
export const updateLog: Transport["updateLog"] = () => request("update/log");
export const testRoute: Transport["testRoute"] = (provider: string, model?: string) =>
  request("test", "POST", model ? { provider, model } : { provider });
export const rememberFolder: Transport["rememberFolder"] = (cwd: string) => request("recent-folders", "POST", { cwd });
export const pickFolder: Transport["pickFolder"] = (start: string, name?: string) => request("folder", "POST", { start, name });
export const readProjectProfile: Transport["readProjectProfile"] = (cwd) => request("project-profile", "POST", { cwd });
export const saveProjectProfile: Transport["saveProjectProfile"] = (fields) => request("project-profile", "PUT", fields);
export const resetProjectProfile: Transport["resetProjectProfile"] = (fields) => request<ProjectProfile>("project-profile", "DELETE", fields);
export const listSandboxes: Transport["listSandboxes"] = () => request("sandboxes");
export const addSandbox: Transport["addSandbox"] = (fields) => request("sandboxes", "POST", fields);
export const changeSandbox: Transport["changeSandbox"] = (name, fields) => request(`sandboxes/${encodeURIComponent(name)}`, "PUT", fields);
export const forgetSandbox: Transport["forgetSandbox"] = (name) => request(`sandboxes/${encodeURIComponent(name)}/identity`, "DELETE");
export const checkSandbox: Transport["checkSandbox"] = (name) => request(`sandboxes/${encodeURIComponent(name)}/check`, "POST");
export const removeSandbox: Transport["removeSandbox"] = (name: string) => request(`sandboxes/${encodeURIComponent(name)}`, "DELETE");
export const setUpSandbox: Transport["setUpSandbox"] = (name: string) =>
  request(`sandboxes/${encodeURIComponent(name)}/setup`, "POST");
export const putSettings: Transport["putSettings"] = (fields) => request("settings", "PUT", fields);
export const signOut: Transport["signOut"] = () => request("sign-out", "POST");
export const changePassword: Transport["changePassword"] = (current, password) => request("password", "POST", { current, password });
export const listMcp: Transport["listMcp"] = () => request("mcp");
export const setMcp: Transport["setMcp"] = (id: string, enabled: boolean) =>
  request(`mcp/${encodeURIComponent(id)}`, "PUT", { enabled });
export const addMcp: Transport["addMcp"] = (name, fields) => request("mcp", "POST", { name, ...fields });
export const changeMcp: Transport["changeMcp"] = (id, fields) => request(`mcp/${encodeURIComponent(id)}/server`, "PUT", fields);
export const removeMcp: Transport["removeMcp"] = (id) => request(`mcp/${encodeURIComponent(id)}`, "DELETE");
export const checkMcpHealth: Transport["checkMcpHealth"] = (id) => request("mcp/health", "POST", {id});
export const browseMcp: Transport["browseMcp"] = (q, category) =>
  request(`mcp/marketplace?q=${encodeURIComponent(q)}&category=${encodeURIComponent(category)}`);
export const refreshMcp: Transport["refreshMcp"] = () => request("mcp/marketplace/refresh", "POST");
export const connectMcp: Transport["connectMcp"] = (repo) => request("mcp/marketplace/connect", "POST", {repo});
export const browseApis: Transport["browseApis"] = (q, category, auth) =>
  request(`apis?q=${encodeURIComponent(q)}&category=${encodeURIComponent(category)}&auth=${encodeURIComponent(auth)}`);
export const refreshApis: Transport["refreshApis"] = () => request("apis/refresh", "POST");
export const listConnections: Transport["listConnections"] = () => request("connections");
export const saveConnection: Transport["saveConnection"] = (id: string, fields) =>
  request(`connections/${encodeURIComponent(id)}`, "PUT", fields);
export const deleteConnection: Transport["deleteConnection"] = (id: string) =>
  request(`connections/${encodeURIComponent(id)}`, "DELETE");
export const listModels: Transport["listModels"] = (id: string) =>
  request(`connections/${encodeURIComponent(id)}/models`);
export const modelUpdates: Transport["modelUpdates"] = (id: string, refresh = false) =>
  request(`connections/${encodeURIComponent(id)}/updates${refresh ? "?refresh=1" : ""}`);
export const codexLogin: Transport["codexLogin"] = () => request("connections/codex/login", "POST");
export const claudeLogin: Transport["claudeLogin"] = () => request("connections/claude/login", "POST");
export const openEvents: Transport["openEvents"] = (id, lastSeq, onEvent, onState) => {
  const resume = lastSeq == null ? "" : "?last=" + encodeURIComponent(lastSeq);
  const source = new EventSource(API_BASE + session(id) + "/events" + resume);
  source.onopen = () => onState?.("open");
  source.onerror = () => onState?.(source.readyState === EventSource.CLOSED ? "closed" : "reconnecting");
  source.onmessage = ({data}) => {
    let event: Event;
    try { event = JSON.parse(data); }
    catch { onState?.("invalid"); return; }
    onEvent(event);
  };
  return () => source.close();
};

export const getWorkflow: Transport["getWorkflow"] = id => request(session(id) + "/workflow");
export const changeWorkflow: Transport["changeWorkflow"] = (id, fields) => request(session(id) + "/workflow", "POST", fields);
export const getInsights: Transport["getInsights"] = () => request("insights");
export const getDiagnostics: Transport["getDiagnostics"] = () => request("diagnostics");
export const getHandoff: Transport["getHandoff"] = (id) => request(session(id) + "/handoff");
export const launchHandoff: Transport["launchHandoff"] = (id, fields) => request(session(id) + "/handoff", "POST", fields);
export const getRecovery: Transport["getRecovery"] = (id) => request(session(id) + "/recovery");
export const actOnRecovery: Transport["actOnRecovery"] = (id, fields) => request(session(id) + "/recovery", "POST", fields);
export const getFailover: Transport["getFailover"] = () => request("failover");
export const saveFailover: Transport["saveFailover"] = (fields) => request("failover", "PUT", fields);
export const classifyFailover: Transport["classifyFailover"] = (status, code) =>
  request("failover/classify", "POST", {status, code});
export const getChanges: Transport["getChanges"] = (id, turn) =>
  request(`${session(id)}/changes${turn ? "?turn=" + encodeURIComponent(turn) : ""}`);
export async function getQuota(): Promise<Quota> {
  const response = await fetch(new URL("../../quota", new URL(API_BASE, document.baseURI)), {cache: "no-store"});
  return response.ok ? response.json() : {windows: []};
}

export const live: Transport = {
  listSessions,
  createSession,
  sendMessage,
  unqueue,
  steer,
  rewindMessage,
  editMessage,
  stop,
  answerPermission,
  patchSession,
  deleteSession,
  listProviders,
  listSkills,
  getSettings,
  listHistory,
  deleteHistory,
  stopBridge,
  restartBridge,
  updateStatus,
  applyUpdate,
  updateLog,
  testRoute,
  pickFolder,
  rememberFolder,
  readProjectProfile,
  saveProjectProfile,
  resetProjectProfile,
  listSandboxes,
  addSandbox,
  changeSandbox,
  forgetSandbox,
  checkSandbox,
  removeSandbox,
  setUpSandbox,
  putSettings,
  signOut,
  changePassword,
  listMcp,
  setMcp,
  addMcp,
  changeMcp,
  removeMcp,
  checkMcpHealth,
  browseMcp,
  refreshMcp,
  connectMcp,
  browseApis,
  refreshApis,
  listConnections,
  saveConnection,
  deleteConnection,
  listModels,
  modelUpdates,
  codexLogin,
  claudeLogin,
  openEvents,
  getWorkflow,
  changeWorkflow,
  getInsights,
  getDiagnostics,
  getHandoff,
  launchHandoff,
  getRecovery,
  actOnRecovery,
  getFailover,
  saveFailover,
  classifyFailover,
  getChanges,
  getQuota
};
