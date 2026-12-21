import assert from "node:assert/strict";
import test from "node:test";
import {activeTierRoutes, benchmarkProgress, importTotals, nextTab, routeMatches, routingDetails, statusTotals} from "../web/freemodels-ui.mjs";
import {providerLabel, selectableProviders} from "../web/settings.js";
import {configureTransport, createStore} from "../web/store.js";

test("Provider pickers omit router sources, but legacy sessions keep their labels", () => {
  const providers = [{id: "freemodels", label: "FreeModels", selectable: true},
    {id: "codex", label: "Codex"}, {id: "freellmapi", label: "FreeLLMAPI", selectable: false},
    {id: "omniroute", label: "OmniRoute", selectable: false}];
  assert.deepEqual(selectableProviders(providers).map(({id}) => id), ["freemodels", "codex"]);
  assert.equal(providerLabel("omniroute", providers), "OmniRoute");
});

test("Source changes refresh the shared provider list without restoring a stale result", async () => {
  const requests = [];
  configureTransport({listProviders: () => new Promise((resolve) => requests.push(resolve))});
  const {actions, state} = createStore();
  const oldLoad = actions.loadProviders();
  const reload = actions.loadProviders({refresh: true});
  const providers = [{id: "freemodels", unavailable_models: ["freemodels-heavy"]}];
  requests[1](providers);
  assert.equal(await reload, providers);
  requests[0]([{id: "freemodels", unavailable_models: []}]);
  assert.equal(await oldLoad, providers);
  assert.equal(await actions.loadProviders(), providers);
  assert.equal(state.providers, providers);
});

test("Benchmark progress counts tested routes, not rate-limited attempts", () => {
  const snapshot = {state: "running", planned_routes: 797, results: [{passed: false},
    {rate_limited: true, router: "omniroute"}, {passed: false, timed_out: true, requeued: true},
    {passed: true}]};
  assert.deepEqual(benchmarkProgress(snapshot), {tested: 2, passed: 1, failed: 1, planned: 797, active: true, limitRouter: "OmniRoute"});
  assert.equal(benchmarkProgress({...snapshot, resume_at: 1000}).active, false);
  assert.deepEqual(benchmarkProgress({...snapshot, state: "limited"}),
    {tested: 2, passed: 1, failed: 1, planned: 797, active: false, limitRouter: "OmniRoute"});
  assert.deepEqual(benchmarkProgress({}), {tested: 0, passed: 0, failed: 0, planned: 0, active: false, limitRouter: undefined});
});

test("Status totals exclude cooling routes and unpinned models", () => {
  const active = {model_id: "ready"};
  const tier = {available: true, routes: [{model_id: "cooling", cooled: true}, active]};
  const tiers = [tier, {available: false}];
  const models = [{pinned: true, available: false}, {pinned: true, available: true}, {pinned: false, available: true}];
  assert.deepEqual(activeTierRoutes(tier), [active]);
  assert.deepEqual(activeTierRoutes(tiers[1]), []);
  assert.deepEqual(statusTotals(tiers, models), {ready: 1, tiers: 2, routes: 1, pinnedReady: 1, pinned: 2});
  assert.deepEqual(statusTotals([], []), {ready: 0, tiers: 0, routes: 0, pinnedReady: 0, pinned: 0});
});

test("Routing details preserve route priority and count only active verified-free routes", () => {
  const first = {model_id: "first", assumed: false};
  const third = {model_id: "third", assumed: true};
  const cooling = {model_id: "second", cooled: true, assumed: false};
  assert.deepEqual(routingDetails([first, cooling, third]), {active: [first, third], cooling: [cooling], verified: 1});
  assert.deepEqual(routingDetails([]), {active: [], cooling: [], verified: 0});
});

test("FreeModels tabs wrap with arrow, Home and End keys", () => {
  const keys = ["benchmark", "status", "sources"];
  assert.equal(nextTab("benchmark", keys, "ArrowLeft"), "sources");
  assert.equal(nextTab("status", keys, "ArrowRight"), "sources");
  assert.equal(nextTab("sources", keys, "ArrowRight"), "benchmark");
  assert.equal(nextTab("sources", keys, "Home"), "benchmark");
  assert.equal(nextTab("benchmark", keys, "End"), "sources");
  assert.equal(nextTab("status", keys, "Enter"), null);
});

test("Import totals combine only current provider results and retain zero counts", () => {
  const first = {matching: 2, unmatched: 1, invalid: 0};
  const second = {matching: 0, unmatched: 0, invalid: 3};
  assert.deepEqual(importTotals([first, null, second]), {matching: 2, unmatched: 1, invalid: 3});
  assert.deepEqual(importTotals([null, second]), second);
  assert.equal(importTotals([null, null]), null);
});

test("FreeModels route filter matches router labels and route fields", () => {
  const row = {router: "freellmapi", model_id: "custom:vendor/model:free", upstream_id: "vendor", tier: "heavy"};
  assert.equal(routeMatches(row, ""), true);
  assert.equal(routeMatches(row, "FreeLLMAPI"), true);
  assert.equal(routeMatches(row, "vendor"), true);
  assert.equal(routeMatches(row, "  HEAVY "), true);
  assert.equal(routeMatches(row, "omniroute"), false);
});
