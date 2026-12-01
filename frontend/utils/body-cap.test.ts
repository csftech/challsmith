import assert from "node:assert/strict";
import { test } from "node:test";

import { capStream, declaredTooLarge, tooLarge } from "./body-cap.ts";

test("declaredTooLarge only trips on a numeric Content-Length over the cap", () => {
  assert.equal(declaredTooLarge("99", 100), false);
  assert.equal(declaredTooLarge("100", 100), false);
  assert.equal(declaredTooLarge("101", 100), true);
  assert.equal(declaredTooLarge(null, 100), false);
  assert.equal(declaredTooLarge("abc", 100), false);
});

test("tooLarge is a 413 with the file_too_large code", async () => {
  const r = tooLarge();
  assert.equal(r.status, 413);
  assert.deepEqual(await r.json(), { detail: "request body too large", code: "file_too_large" });
});

test("tooLarge takes an optional code", async () => {
  assert.deepEqual(await tooLarge("archive_too_large").json(), { detail: "request body too large", code: "archive_too_large" });
});

test("capStream passes maxBytes through intact and errors on byte maxBytes + 1", async () => {
  const state = { exceeded: false };
  const src = new ReadableStream<Uint8Array>({
    start(c) {
      c.enqueue(new Uint8Array(6).fill(1));
      c.enqueue(new Uint8Array(6).fill(2)); // crosses the cap of 10
      c.close();
    },
  });
  const reader = src.pipeThrough(capStream(10, state)).getReader();
  const got: number[] = [];
  await assert.rejects(async () => {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) return;
      got.push(...value);
    }
  });
  assert.equal(state.exceeded, true);
  assert.ok(got.length <= 10);
  assert.deepEqual(got.slice(0, 6), [1, 1, 1, 1, 1, 1]);
});

test("capStream lets exactly maxBytes through without error", async () => {
  const state = { exceeded: false };
  const src = new ReadableStream<Uint8Array>({ start(c) { c.enqueue(new Uint8Array(10)); c.close(); } });
  const out = await new Response(src.pipeThrough(capStream(10, state))).arrayBuffer();
  assert.equal(out.byteLength, 10);
  assert.equal(state.exceeded, false);
});
