export function splitMount(mount: string | null): { from: string; path: string; rw: boolean } {
  if (!mount) return { from: "", path: "/app", rw: false };
  const i = mount.indexOf(":");
  const rest = mount.slice(i + 1);
  const rw = rest.endsWith(":rw");
  return { from: mount.slice(0, i), path: rw ? rest.slice(0, -":rw".length) : rest, rw };
}

export function joinMount(from: string, path: string, rw: boolean, others: string[]): string | null {
  if (!from || !others.includes(from)) return null;
  const base = `${from}:${path.trim()}`;
  return rw ? `${base}:rw` : base;
}
