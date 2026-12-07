import assert from "node:assert/strict";
import { test } from "node:test";

import { isFlagPrefix } from "./flag.ts";

test("isFlagPrefix accepts letters, digits, underscore and hyphen", () => {
  assert.equal(isFlagPrefix("CTF"), true);
  assert.equal(isFlagPrefix("my_lab-2"), true);
  assert.equal(isFlagPrefix(" CTF "), true);
  assert.equal(isFlagPrefix("x".repeat(32)), true);
});

test("isFlagPrefix rejects everything else", () => {
  assert.equal(isFlagPrefix(""), false);
  assert.equal(isFlagPrefix("A B"), false);
  assert.equal(isFlagPrefix("CTF{"), false);
  assert.equal(isFlagPrefix("中文"), false);
  assert.equal(isFlagPrefix("x".repeat(33)), false);
});
