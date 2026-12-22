// Hands back the previous model node when nothing in it changed, so Vue skips that component.
// Only arrays and nodes (objects with `kind`) are compared by content; store objects compare by identity.
export function reuse<T>(previous: unknown, next: T): T {
  if (previous === next) return next;
  if (Array.isArray(next)) {
    if (!Array.isArray(previous)) return next;
    const byKey = new Map<unknown, unknown>();
    for (const item of previous) if (item?.kind) byKey.set(item.kind + ":" + item.key, item);
    const items = next.map((item, index) => reuse(item?.kind ? byKey.get(item.kind + ":" + item.key) : previous[index], item));
    return (items.length === previous.length && items.every((item, index) => item === previous[index])
      ? previous : items) as T;
  }
  const node = next as Record<string, unknown> | null;
  const old = previous as Record<string, unknown> | null | undefined;
  if (!old || !node || typeof node !== "object" || !node.kind) return next;
  const copy: Record<string, unknown> = {};
  let same = Object.keys(node).length === Object.keys(old).length;
  for (const key of Object.keys(node)) {
    copy[key] = reuse(old[key], node[key]);
    if (copy[key] !== old[key]) same = false;
  }
  return (same ? old : copy) as T;
}
