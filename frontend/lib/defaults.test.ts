import assert from "node:assert/strict";
import { test } from "node:test";

import { isCategory, isChallengeValue } from "./defaults.ts";

test("isChallengeValue accepts whole numbers of 1 or more", () => {
  for (const ok of ["10", " 10 ", "1"]) {
    assert.equal(isChallengeValue(ok), true, ok);
  }
});

test("isChallengeValue rejects zero, negatives, fractions, text and unsafe integers", () => {
  for (const bad of ["0", "-1", "1.5", "", "abc", "9007199254740993"]) {
    assert.equal(isChallengeValue(bad), false, bad);
  }
});

test("isCategory accepts 1 to 80 characters after trimming, counted as Python does", () => {
  for (const ok of ["Lab", " Lab ", "x".repeat(80), "中".repeat(80), "😀".repeat(80)]) {
    assert.equal(isCategory(ok), true, ok);
  }
});

test("isCategory rejects blank and longer text", () => {
  for (const bad of ["", "   ", "x".repeat(81), "😀".repeat(81)]) {
    assert.equal(isCategory(bad), false, bad);
  }
});
