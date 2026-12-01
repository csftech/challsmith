export type TreeNode = {
  kind: "group" | "root" | "folder" | "file";
  name: string;
  path: string;
  size?: number;
  children: TreeNode[];
};

export const parentDir = (path: string): string => path.slice(0, Math.max(path.lastIndexOf("/"), 0));
export const baseName = (path: string): string => path.slice(path.lastIndexOf("/") + 1);
export const isUnder = (path: string, folder: string): boolean => path === folder || path.startsWith(`${folder}/`);

const byKindThenName = (a: TreeNode, b: TreeNode) =>
  (a.kind === "file" ? 1 : 0) - (b.kind === "file" ? 1 : 0) || a.name.localeCompare(b.name);

// roots: "shared" and "services/<name>"; they always appear unless a filter is active.
export function buildTree(files: { path: string; size: number }[], roots: string[], filter = ""): TreeNode[] {
  const q = filter.trim().toLowerCase();
  const nodes = new Map<string, TreeNode>();
  const make = (kind: TreeNode["kind"], path: string, size?: number) => {
    const n: TreeNode = { kind, name: baseName(path), path, children: [], ...(size === undefined ? {} : { size }) };
    nodes.set(path, n);
    return n;
  };
  const top: TreeNode[] = [];
  const services = make("group", "services");
  for (const r of roots) {
    const n = make("root", r);
    (r.startsWith("services/") ? services.children : top).push(n);
  }
  top.push(services);
  for (const f of files) {
    if (q && !f.path.toLowerCase().includes(q)) continue;
    const root = roots.find((r) => isUnder(f.path, r));
    if (!root || f.path === root) continue;
    let dir = parentDir(f.path);
    const chain: string[] = [];
    while (dir !== root) { chain.unshift(dir); dir = parentDir(dir); }
    let parent = nodes.get(root)!;
    for (const p of chain) {
      let n = nodes.get(p);
      if (!n) { n = make("folder", p); parent.children.push(n); }
      parent = n;
    }
    parent.children.push(make("file", f.path, f.size));
  }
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
