import assert from "node:assert/strict";
import { test } from "node:test";

import { isWaitSeconds } from "./startup.ts";

test("isWaitSeconds accepts whole numbers from 0 to 120", () => {
  assert.equal(isWaitSeconds("0"), true);
  assert.equal(isWaitSeconds("30"), true);
  assert.equal(isWaitSeconds("120"), true);
  assert.equal(isWaitSeconds(" 45 "), true);
});

test("isWaitSeconds rejects everything else", () => {
  assert.equal(isWaitSeconds(""), false);
  assert.equal(isWaitSeconds("-1"), false);
  assert.equal(isWaitSeconds("121"), false);
  assert.equal(isWaitSeconds("1.5"), false);
  assert.equal(isWaitSeconds("abc"), false);
  assert.equal(isWaitSeconds("1e2"), false);
});
