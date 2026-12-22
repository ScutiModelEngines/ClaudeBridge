import assert from "node:assert/strict";
import test from "node:test";
import {nextTab} from "../web/dom.mjs";
import {providerLabel, selectableProviders} from "../web/settings.js";
import {configureTransport, createStore} from "../web/store.js";

test("Provider pickers omit router sources, but legacy sessions keep their labels", () => {
  const providers = [{id: "freemodels", label: "FreeRouter", selectable: true},
    {id: "codex", label: "Codex"}, {id: "freellmapi", label: "FreeLLMAPI", selectable: false},
    {id: "omniroute", label: "OmniRoute", selectable: false}];
  assert.deepEqual(selectableProviders(providers).map(({id}) => id), ["freemodels", "codex"]);
  assert.equal(providerLabel("omniroute", providers), "OmniRoute");
});

test("A reload refreshes the shared provider list without restoring a stale result", async () => {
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

test("Tabs wrap with arrow, Home and End keys", () => {
  const keys = ["benchmark", "status", "sources"];
  assert.equal(nextTab("benchmark", keys, "ArrowLeft"), "sources");
  assert.equal(nextTab("status", keys, "ArrowRight"), "sources");
  assert.equal(nextTab("sources", keys, "ArrowRight"), "benchmark");
  assert.equal(nextTab("sources", keys, "Home"), "benchmark");
  assert.equal(nextTab("benchmark", keys, "End"), "sources");
  assert.equal(nextTab("status", keys, "Enter"), null);
});
