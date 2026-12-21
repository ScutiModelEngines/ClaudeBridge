// Pure FreeModels Connections controls, shared with the Node tests.
export const ROUTER_LABELS = {omniroute: "OmniRoute", freellmapi: "FreeLLMAPI", opencode: "OpenCode", freeclaudecode: "FreeClaudeCode", openllm: "OpenLLM", ninerouter: "9Router"};

export function nextTab(current, keys, key) {
  const index = keys.indexOf(current);
  if (index < 0) return null;
  if (key === "ArrowRight") return keys[(index + 1) % keys.length];
  if (key === "ArrowLeft") return keys[(index - 1 + keys.length) % keys.length];
  if (key === "Home") return keys[0];
  if (key === "End") return keys[keys.length - 1];
  return null;
}

export function benchmarkProgress(snapshot) {
  const results = snapshot.results ?? [];
  const limit = results.findLast((result) => result.rate_limited);
  return {
    tested: results.filter((result) => !result.rate_limited && !result.requeued).length,
    planned: snapshot.planned_routes ?? 0,
    active: snapshot.state === "running" && !snapshot.resume_at,
    limitRouter: ROUTER_LABELS[limit?.router] ?? limit?.router,
  };
}

export function routeMatches(candidate, query) {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return [candidate.router, ROUTER_LABELS[candidate.router] ?? "", candidate.model_id,
    candidate.upstream_id ?? "", candidate.tier ?? ""].join(" ").toLowerCase().includes(needle);
}
