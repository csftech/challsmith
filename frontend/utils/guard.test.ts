import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";

import { deny } from "./guard.ts";

// internal and untyped: what next build uses to turn a matcher into the regexp it tests pathnames with
const { getMiddlewareMatchers } = createRequire(import.meta.url)("next/dist/build/analysis/get-page-static-info.js") as {
  getMiddlewareMatchers: (matchers: string[], nextConfig: object) => { regexp: string }[];
};

const HOSTS = ["localhost:3000", "127.0.0.1:3000"];
const ask = (o: Partial<Parameters<typeof deny>[0]> = {}) =>
  deny({ method: "GET", host: "localhost:3000", origin: null, path: "/api/challenges/x/upload", session: true, ...o }, HOSTS);

test("a Host outside the allow-list gets 421 before anything else", async () => {
  for (const host of ["evil.example:3000", "localhost:3001", "", null]) {
    const res = ask({ host, method: "POST", session: false });
    assert.equal(res?.status, 421, String(host));
    assert.equal(await res.text(), "host not allowed");
  }
  assert.equal(ask({ host: "LOCALHOST:3000" }), null);
  assert.equal(ask({ host: "127.0.0.1:3000" }), null);
});

test("writes without a matching Origin get 403, reads need none", async () => {
  for (const method of ["POST", "PUT", "DELETE", "PATCH"]) {
    for (const origin of [null, "http://evil.example:3000", "http://localhost:3001", "null", "not a url"]) {
      const res = ask({ method, origin, session: false });
      assert.equal(res?.status, 403, `${method} ${origin}`);
      assert.deepEqual(await res.json(), { detail: "bad origin" });
    }
    assert.equal(ask({ method, origin: "http://localhost:3000" }), null, method);
  }
  assert.equal(ask({ method: "GET" }), null);
  assert.equal(ask({ method: "HEAD" }), null);
  assert.equal(ask({ method: "GET", origin: "http://evil.example" }), null);
});

test("api calls without a session get 401, except login and logout", async () => {
  for (const method of ["GET", "PUT"]) {
    const res = ask({ method, origin: "http://localhost:3000", session: false, path: "/api/challenges/x/files/shared/a" });
    assert.equal(res?.status, 401, method);
    assert.deepEqual(await res.json(), { detail: "not logged in" });
  }
  for (const path of ["/api/login", "/api/logout"]) assert.equal(ask({ method: "POST", origin: "http://localhost:3000", session: false, path }), null);
  // pages: proxy.ts redirects them to /login itself
  assert.equal(ask({ path: "/c/x", session: false }), null);
});

test("an allowed request passes", () => {
  assert.equal(ask({ method: "POST", origin: "http://localhost:3000", path: "/api/sync/archive/preview" }), null);
  assert.equal(ask({ method: "PUT", host: "127.0.0.1:3000", origin: "http://127.0.0.1:3000", path: "/api/challenges/x/files/a" }), null);
});

// Next reads the matcher from proxy.ts as a literal (it cannot follow imports), so take it from the source and let
// Next's own getMiddlewareMatchers anchor it: ^(/_next/data/<id>)?/<pattern>(.json|.rsc|...)?[/#?]?$
// At request time Next runs the proxy when that regexp matches the pathname or its decoded form.
const source = readFileSync(new URL("../proxy.ts", import.meta.url), "utf8");
const literal = /matcher:\s*\[\s*("(?:[^"\\]|\\.)*")\s*\]/.exec(source);
assert.ok(literal, "proxy.ts must declare matcher: [\"...\"]");
const [{ regexp }] = getMiddlewareMatchers([JSON.parse(literal[1])], {});
const re = new RegExp(regexp);
const proxied = (p: string) => re.test(p) || re.test(decodeURIComponent(p));

test("the proxy skips exactly the three large-body routes", () => {
  for (const p of [
    "/api/challenges/x/upload",
    "/api/challenges/my-chall/files/services/app/index.php",
    "/api/challenges/x/files/a",
    "/api/challenges/x/files/a%20b.txt",
    "/api/sync/archive/preview",
    "/_next/static/chunks/a.js",
  ]) assert.equal(proxied(p), false, p);
});

test("every other path still goes through the proxy", () => {
  for (const p of [
    "/", "/login", "/c/x", "/c/x/publish", "/sync", "/new", "/cleanup",
    "/api/login", "/api/logout", "/api/auth/me", "/api/backup",
    "/api/challenges", "/api/challenges/order", "/api/challenges/x", "/api/challenges/x/publish",
    "/api/challenges/x/files-move", "/api/challenges/x/files-delete", "/api/challenges/x/files-archive",
    "/api/challenges/x/files", "/api/challenges/x/files/", "/api/challenges/x/filesx/a",
    "/api/challenges/x/upload/", "/api/challenges/x/upload/a", "/api/challenges/x/uploadx", "/api/challenges/x/upload.json",
    "/api/challenges//upload", "/api/challenges/a/b/upload", "/api/challenges/x%2Fy/upload", "/api/challenges/upload",
    "/api/xapi/challenges/x/upload", "/c/api/challenges/x/upload", "/_next/data/b/api/challenges/x/upload",
    "/api/sync/archive", "/api/sync/archive/preview/", "/api/sync/archive/previewx", "/api/sync/archive/preview.rsc",
    "/api/sync/apply", "/api/sync/git/preview", "/api/sync/archive/preview/x",
  ]) assert.equal(proxied(p), true, p);
});
