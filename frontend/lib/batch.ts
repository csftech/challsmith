import type { Batch, BatchItem, Summary } from "./api.ts";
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

// The challenge being published, or between two challenges the next one waiting.
export function progress(batch: Batch) {
  const running = batch.items.find((i) => i.status === "running");
  const current: BatchItem | undefined = running ?? batch.items.find((i) => i.status === "waiting");
  const number = current ? batch.items.indexOf(current) + 1 : 0;
  const counts: Record<BatchItem["status"], number> = {
    waiting: 0, running: 0, succeeded: 0, failed: 0, skipped: 0, cancelled: 0,
  };
  for (const item of batch.items) counts[item.status] += 1;
  const settled = batch.items.length - counts.waiting - counts.running;
  return { current, number, settled, counts };
}
