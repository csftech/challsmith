import assert from "node:assert/strict";
import { test } from "node:test";

import { joinMount, splitMount } from "./mount.ts";

test("splitMount splits at the first colon, defaults to /app", () => {
  assert.deepEqual(splitMount("php:/app"), { from: "php", path: "/app", rw: false });
  assert.deepEqual(splitMount("php:/app:rw"), { from: "php", path: "/app", rw: true });
  assert.deepEqual(splitMount(null), { from: "", path: "/app", rw: false });
  assert.deepEqual(splitMount(""), { from: "", path: "/app", rw: false });
});

test("joinMount drops the mount when the source is gone", () => {
  assert.equal(joinMount("php", "/app", false, ["php", "db"]), "php:/app");
  assert.equal(joinMount("php", " /srv ", false, ["php"]), "php:/srv");
  assert.equal(joinMount("php", "/app", true, ["php"]), "php:/app:rw");
  assert.equal(joinMount("php", "/app", true, ["db"]), null);
  assert.equal(joinMount("", "/app", false, ["php"]), null);
});
