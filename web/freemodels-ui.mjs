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

export function activeTierRoutes(tier) {
  return (tier.routes ?? []).filter((route) => !route.cooled);
}

export function routingDetails(routes) {
  const active = routes.filter((route) => !route.cooled);
  return {
    active,
    cooling: routes.filter((route) => route.cooled),
    verified: active.filter((route) => !route.assumed).length,
  };
}

export function statusTotals(tiers, models) {
  const pinned = models.filter((model) => model.pinned);
  return {
    ready: tiers.filter((tier) => tier.available).length,
    tiers: tiers.length,
    routes: tiers.reduce((total, tier) => total + activeTierRoutes(tier).length, 0),
    pinnedReady: pinned.filter((model) => model.available).length,
    pinned: pinned.length,
  };
}

export function benchmarkProgress(snapshot) {
  const results = snapshot.results ?? [];
  const limit = results.findLast((result) => result.rate_limited);
  const settled = results.filter((result) => !result.rate_limited && !result.requeued);
  const passed = settled.filter((result) => result.passed).length;
  return {
    tested: settled.length,
    passed,
    failed: settled.length - passed,
    planned: snapshot.planned_routes ?? 0,
    active: snapshot.state === "running" && !snapshot.resume_at,
    limitRouter: ROUTER_LABELS[limit?.router] ?? limit?.router,
  };
}

export function importTotals(counts) {
  const ready = counts.filter(Boolean);
  if (!ready.length) return null;
  return ready.reduce((total, row) => ({
    matching: total.matching + row.matching,
    unmatched: total.unmatched + row.unmatched,
    invalid: total.invalid + row.invalid,
  }), {matching: 0, unmatched: 0, invalid: 0});
}

export function routeMatches(candidate, query) {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return [candidate.router, ROUTER_LABELS[candidate.router] ?? "", candidate.model_id,
    candidate.upstream_id ?? "", candidate.tier ?? ""].join(" ").toLowerCase().includes(needle);
}
