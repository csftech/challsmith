export function splitMount(mount: string | null): { from: string; path: string } {
  if (!mount) return { from: "", path: "/app" };
  const i = mount.indexOf(":");
  return { from: mount.slice(0, i), path: mount.slice(i + 1) };
}

export function joinMount(from: string, path: string, others: string[]): string | null {
  return from && others.includes(from) ? `${from}:${path.trim()}` : null;
}
