import assert from "node:assert/strict";
import { test } from "node:test";

import { baseName, buildTree, isUnder, moveTargets, parentDir, rootOf, targetsFor, topmost } from "./tree.ts";

const f = (path: string) => ({ path, size: 1 });
const names = (n: { name: string }[]) => n.map((x) => x.name);

test("buildTree nests folders, folders before files, names only", () => {
  const tree = buildTree([f("services/app/b.php"), f("services/app/a/x.css")], ["services/app"]);
  const app = tree[0].children[0];
  assert.equal(app.path, "services/app");
  assert.deepEqual(names(app.children), ["a", "b.php"]);
  assert.deepEqual(app.children.map((c) => c.kind), ["folder", "file"]);
  assert.equal(app.children[0].children[0].path, "services/app/a/x.css");
});

test("buildTree always shows roots, even empty shared", () => {
  const tree = buildTree([f("services/app/Dockerfile")], ["shared", "services/app"]);
  const shared = tree.find((n) => n.path === "shared");
  assert.equal(shared?.kind, "root");
  assert.deepEqual(shared?.children, []);
});

test("services is a group holding service roots", () => {
  const tree = buildTree([], ["shared", "services/web", "services/db"]);
  const group = tree.find((n) => n.kind === "group");
  assert.equal(group?.path, "services");
  assert.deepEqual(names(group!.children), ["db", "web"]);
  assert.equal(group!.children[0].kind, "root");
});

test("filter keeps matches and their parents, case-insensitive", () => {
  const tree = buildTree(
    [f("services/app/a/x.css"), f("services/app/b.php"), f("shared/y.txt")],
    ["shared", "services/app"], "CSS");
  assert.deepEqual(names(tree), ["services"]);
  const app = tree[0].children[0];
  assert.deepEqual(names(app.children), ["a"]);
  assert.deepEqual(names(app.children[0].children), ["x.css"]);
});

test("parentDir / baseName / isUnder", () => {
  assert.equal(parentDir("shared/a/b.txt"), "shared/a");
  assert.equal(parentDir("shared"), "");
  assert.equal(baseName("shared/a/b.txt"), "b.txt");
  assert.equal(isUnder("shared/a/b", "shared/a"), true);
  assert.equal(isUnder("shared/ab", "shared/a"), false);
  assert.equal(isUnder("shared/a", "shared/a"), true);
});

test("targetsFor moves each item under the destination", () => {
  assert.deepEqual(targetsFor(["shared/a", "services/app/b.php"], "shared/x"), [
    { src: "shared/a", dst: "shared/x/a" },
    { src: "services/app/b.php", dst: "shared/x/b.php" },
  ]);
});

test("topmost drops paths under another one, keeps order, no duplicates", () => {
  assert.deepEqual(topmost(["shared/site/a.php", "shared/site", "shared/b", "shared/site", "shared/sitex"]),
    ["shared/site", "shared/b", "shared/sitex"]);
  assert.deepEqual(topmost([]), []);
});

test("moveTargets skips items already in the destination", () => {
  assert.deepEqual(moveTargets(["shared/a", "shared/x/b", "shared/y/c"], "shared/x"),
    [{ src: "shared/a", dst: "shared/x/a" }, { src: "shared/y/c", dst: "shared/x/c" }]);
  assert.deepEqual(moveTargets(["shared/x/b"], "shared/x"), []);
});

test("files outside the roots go into a read-only (other) group at the end", () => {
  const tree = buildTree([f("README.md"), f("writeup/x"), f("shared/a"), f("services/old/y")], ["shared", "services/app"], "", "Other");
  assert.deepEqual(names(tree), ["shared", "services", "Other"]);
  const other = tree[2];
  assert.equal(other.kind, "group");
  assert.equal(other.path, "(other)");
  assert.equal(other.readonly, true);
  assert.deepEqual(names(other.children), ["services", "writeup", "README.md"]);
  assert.equal(other.children[1].children[0].path, "writeup/x");
  assert.equal(other.children[1].readonly, true);
  assert.equal(other.children[2].readonly, true);
  assert.deepEqual(tree[0].children.map((c) => c.path), ["shared/a"]);
  assert.deepEqual(tree[1].children[0].children, []);
});

test("no other group without stray files; filter only keeps matching stray files", () => {
  assert.deepEqual(names(buildTree([f("shared/a")], ["shared"])), ["shared", "services"]);
  const tree = buildTree([f("README.md"), f("notes.txt")], ["shared"], "readme");
  assert.deepEqual(names(tree), ["(other)"]);
  assert.deepEqual(names(tree[0].children), ["README.md"]);
  assert.deepEqual(names(buildTree([f("notes.txt")], ["shared"], "zzz")), []);
});

test("a path that is both a file and a folder keeps the folder children visible", () => {
  const tree = buildTree([f("shared/a"), f("shared/a/b.txt")], ["shared"]);
  const kids = tree[0].children;
  assert.deepEqual(kids.map((c) => `${c.kind}:${c.path}`), ["folder:shared/a", "file:shared/a"]);
  assert.equal(kids[0].children[0].path, "shared/a/b.txt");
  assert.deepEqual(kids[1].children, []);
});

test("a file stored at a root's own path is shown read-only in the other group", () => {
  const tree = buildTree([f("shared"), f("services/app"), f("services/app/x")], ["shared", "services/app"]);
  assert.deepEqual(names(tree), ["shared", "services", "(other)"]);
  assert.deepEqual(tree[0].children, []);
  assert.deepEqual(tree[1].children[0].children.map((c) => c.path), ["services/app/x"]);
  const other = tree[2];
  assert.deepEqual(other.children.map((c) => `${c.kind}:${c.path}`), ["folder:services", "file:shared"]);
  assert.deepEqual(other.children[0].children.map((c) => `${c.kind}:${c.path}`), ["file:services/app"]);
  assert.equal(other.children[1].readonly, true);
  assert.equal(other.children[0].children[0].readonly, true);
});

test("rootOf: only a path strictly under a root has one (the editable files)", () => {
  const roots = ["shared", "services/app"];
  assert.equal(rootOf("shared/a.txt", roots), "shared");
  assert.equal(rootOf("services/app/x/y.php", roots), "services/app");
  for (const p of ["shared", "services/app", "services/appx/a", "sharedx", "README.md", "services/old/a", ""]) {
    assert.equal(rootOf(p, roots), undefined, p);
  }
});
