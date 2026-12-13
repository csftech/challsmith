import assert from "node:assert/strict";
import { test } from "node:test";

import type { Batch, BatchItem, Summary } from "./api.ts";
import { chosen, progress, skipCount, toggle, toggleAll } from "./batch.ts";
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

const batchOf = (...statuses: BatchItem["status"][]): Batch => ({
  id: 1, status: "running", cancel_requested: false,
  items: statuses.map((status, i) => ({ slug: `c${i}`, name: `C${i}`, status, note: null, run_id: null })),
});

test("progress names the challenge being published and counts each status", () => {
  const p = progress(batchOf("succeeded", "skipped", "running", "waiting"));
  assert.equal(p.current?.slug, "c2");
  assert.equal(p.number, 3);
  assert.equal(p.settled, 2);
  assert.deepEqual(p.counts, { waiting: 1, running: 1, succeeded: 1, failed: 0, skipped: 1, cancelled: 0 });
});

test("between two challenges the next waiting one is current", () => {
  const p = progress(batchOf("failed", "waiting", "waiting"));
  assert.equal(p.current?.slug, "c1");
  assert.equal(p.number, 2);
});

test("an ended batch has no current challenge", () => {
  const p = progress({ ...batchOf("succeeded", "cancelled"), status: "cancelled" });
  assert.equal(p.current, undefined);
  assert.equal(p.number, 0);
  assert.equal(p.settled, 2);
});
