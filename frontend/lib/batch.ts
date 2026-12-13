import type { Summary } from "./api.ts";
import type { Group } from "./order.ts";

export function toggle(selected: ReadonlySet<string>, slug: string): Set<string> {
  const next = new Set(selected);
  if (next.has(slug)) {
    next.delete(slug);
  } else {
    next.add(slug);
  }
  return next;
}

export function toggleAll(shown: Summary[], selected: ReadonlySet<string>): Set<string> {
  const allSelected = shown.length > 0 && shown.every((i) => selected.has(i.slug));
  if (allSelected) return new Set();
  return new Set(shown.map((i) => i.slug));
}

// Screen order, so the batch publishes in the order the user sees.
export function chosen(groups: Group[], selected: ReadonlySet<string>): Summary[] {
  const shown = groups.flatMap((g) => g.items);
  return shown.filter((i) => selected.has(i.slug));
}

// Same rule as the server: a published challenge missing from CTFd is published again.
export function skipCount(items: Summary[]): number {
  return items.filter((i) => i.publish === "published" && !i.ctfd_missing).length;
}
