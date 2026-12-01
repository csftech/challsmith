export type TreeNode = {
  kind: "group" | "root" | "folder" | "file";
  name: string;
  path: string;
  size?: number;
  readonly?: boolean; // in the (other) group: shown, never actionable
  children: TreeNode[];
};

export const parentDir = (path: string): string => path.slice(0, Math.max(path.lastIndexOf("/"), 0));
export const baseName = (path: string): string => path.slice(path.lastIndexOf("/") + 1);
export const isUnder = (path: string, folder: string): boolean => path === folder || path.startsWith(`${folder}/`);
// the root a path lies strictly under; files with none (outside the roots, or at a root's own path) are read-only strays
export const rootOf = (path: string, roots: string[]): string | undefined => roots.find((r) => path.startsWith(`${r}/`));

const byKindThenName = (a: TreeNode, b: TreeNode) =>
  (a.kind === "file" ? 1 : 0) - (b.kind === "file" ? 1 : 0) || a.name.localeCompare(b.name);

// roots: "shared" and "services/<name>"; they always appear unless a filter is active.
// Files under no root go into a read-only group "(other)" (path cannot clash with a real one) at the end.
export function buildTree(files: { path: string; size: number }[], roots: string[], filter = "", otherLabel = "(other)"): TreeNode[] {
  const q = filter.trim().toLowerCase();
  const nodes = new Map<string, TreeNode>(); // roots and folders only, so a file never swallows a folder of the same path
  const strays = new Map<string, TreeNode>(); // same, inside the other group
  const make = (kind: TreeNode["kind"], path: string, size?: number, readonly = false) => {
    const n: TreeNode = { kind, name: baseName(path), path, children: [], ...(size === undefined ? {} : { size }), ...(readonly ? { readonly } : {}) };
    return n;
  };
  const top: TreeNode[] = [];
  const services = make("group", "services");
  nodes.set("services", services);
  for (const r of roots) {
    const n = make("root", r);
    nodes.set(r, n);
    (r.startsWith("services/") ? services.children : top).push(n);
  }
  top.push(services);
  const other: TreeNode = { ...make("group", "(other)", undefined, true), name: otherLabel };
  for (const f of files) {
    if (q && !f.path.toLowerCase().includes(q)) continue;
    const root = rootOf(f.path, roots);
    const ro = !root;
    const map = ro ? strays : nodes;
    let parent = ro ? other : nodes.get(root)!;
    const chain: string[] = [];
    for (let dir = parentDir(f.path); dir !== (root ?? ""); dir = parentDir(dir)) chain.unshift(dir);
    for (const p of chain) {
      let n = map.get(p);
      if (!n) { n = make("folder", p, undefined, ro); map.set(p, n); parent.children.push(n); }
      parent = n;
    }
    parent.children.push(make("file", f.path, f.size, ro));
  }
  if (other.children.length) top.push(other);
  const sort = (n: TreeNode) => { n.children.sort(byKindThenName); n.children.forEach(sort); };
  top.forEach(sort);
  if (!q) return top;
  const prune = (n: TreeNode): boolean => {
    n.children = n.children.filter(prune);
    return n.kind === "file" || n.children.length > 0;
  };
  return top.filter(prune);
}

export const targetsFor = (items: string[], destDir: string): { src: string; dst: string }[] =>
  items.map((src) => ({ src, dst: `${destDir}/${baseName(src)}` }));

// drops a path equal to or under another one; keeps order
export const topmost = (paths: string[]): string[] =>
  paths.filter((p, i) => !paths.some((q, j) => (q !== p || j < i) && j !== i && isUnder(p, q)));

// move targets, leaving out items that already sit in destDir
export const moveTargets = (items: string[], destDir: string) =>
  targetsFor(items.filter((i) => parentDir(i) !== destDir), destDir);
