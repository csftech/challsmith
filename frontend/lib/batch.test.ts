import assert from "node:assert/strict";
import { test } from "node:test";

import type { Summary } from "./api.ts";
import { chosen, skipCount, toggle, toggleAll } from "./batch.ts";
import { groupByCategory } from "./order.ts";

const item = (slug: string, category = "web", publish: Summary["publish"] = "draft", ctfd_missing = false): Summary => ({
  slug, name: slug.toUpperCase(), category, publish, scenario: "single", sync: "never", updated_at: "", position: 0,
  ctfd_id: publish === "draft" ? null : 1, ctfd_missing, template: null, services: 1, value: 10,
});

test("toggle adds or removes one challenge and leaves the given set alone", () => {
  const before = new Set(["a"]);
  assert.deepEqual([...toggle(before, "b")], ["a", "b"]);
  assert.deepEqual([...toggle(before, "a")], []);
  assert.deepEqual([...before], ["a"]);
});

test("toggleAll selects exactly the shown challenges, or clears them when all are selected", () => {
  const shown = [item("a"), item("b")];
  assert.deepEqual([...toggleAll(shown, new Set(["hidden"]))], ["a", "b"]);
  assert.deepEqual([...toggleAll(shown, new Set(["a"]))], ["a", "b"]);
  assert.deepEqual([...toggleAll(shown, new Set(["a", "b"]))], []);
  assert.deepEqual([...toggleAll([], new Set())], []);
});

test("chosen keeps the screen order and ignores selected challenges that are not shown", () => {
  const groups = groupByCategory([item("a", "web"), item("x", "pwn"), item("b", "web")]);
  assert.deepEqual(chosen(groups, new Set(["x", "b", "a", "gone"])).map((i) => i.slug), ["a", "b", "x"]);
});

test("skipCount counts published challenges that still exist on CTFd", () => {
  const items = [item("p", "web", "published"), item("m", "web", "modified"), item("d"), item("g", "web", "published", true)];
  assert.equal(skipCount(items), 1);
});
