import assert from "node:assert/strict";
import test from "node:test";
import {pickListItem} from "../web/list-selection.mjs";

test("plain click replaces a selection and Ctrl or Cmd toggles rows", () => {
  const ids = ["a", "b", "c"];
  const picked = new Set(["a", "c"]);
  let anchor = pickListItem(picked, ids, "b", "c", {});
  assert.deepEqual(picked, new Set(["b"]));
  anchor = pickListItem(picked, ids, "a", anchor, {ctrlKey: true});
  assert.deepEqual(picked, new Set(["a", "b"]));
  anchor = pickListItem(picked, ids, "b", anchor, {metaKey: true});
  assert.deepEqual(picked, new Set(["a"]));
  assert.equal(anchor, "b");
});

test("Shift replaces a range and Ctrl+Shift adds a range from the same anchor", () => {
  const ids = ["d", "c", "b", "a", "e"];
  const picked = new Set(["e"]);
  let anchor = pickListItem(picked, ids, "a", "b", {shiftKey: true});
  assert.deepEqual(picked, new Set(["a", "b"]));
  anchor = pickListItem(picked, ids, "d", anchor, {ctrlKey: true, shiftKey: true});
  assert.deepEqual(picked, new Set(["a", "b", "c", "d"]));
  assert.equal(anchor, "b");
});

test("Shift starts a new range when the prior anchor is hidden", () => {
  const picked = new Set(["c"]);
  const anchor = pickListItem(picked, ["a", "c"], "a", "b", {shiftKey: true});
  assert.deepEqual(picked, new Set(["a"]));
  assert.equal(anchor, "a");
});
