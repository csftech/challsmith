import assert from "node:assert/strict";
import { test } from "node:test";

import { joinMount, splitMount } from "./mount.ts";

test("splitMount splits at the first colon, defaults to /app", () => {
  assert.deepEqual(splitMount("php:/app"), { from: "php", path: "/app" });
  assert.deepEqual(splitMount(null), { from: "", path: "/app" });
  assert.deepEqual(splitMount(""), { from: "", path: "/app" });
});

test("joinMount drops the mount when the source is gone", () => {
  assert.equal(joinMount("php", "/app", ["php", "db"]), "php:/app");
  assert.equal(joinMount("php", " /srv ", ["php"]), "php:/srv");
  assert.equal(joinMount("php", "/app", ["db"]), null);
  assert.equal(joinMount("", "/app", ["php"]), null);
});
