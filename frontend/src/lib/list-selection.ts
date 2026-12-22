export interface SelectionModifiers {
  ctrlKey?: boolean;
  metaKey?: boolean;
  shiftKey?: boolean;
}

// Pick in display order and track the anchor by ID so reordering preserves it.
export function pickListItem(picked: Set<string>, ids: readonly string[], id: string, anchor: string | null | undefined,
  {ctrlKey, metaKey, shiftKey}: SelectionModifiers): string {
  const toggle = ctrlKey || metaKey;
  if (!toggle) picked.clear();
  if (shiftKey) {
    const index = ids.indexOf(id);
    const anchorIndex = anchor == null ? -1 : ids.indexOf(anchor);
    const start = anchorIndex === -1 ? index : anchorIndex;
    for (let i = Math.min(start, index); i <= Math.max(start, index); i++) picked.add(ids[i]);
    return ids[start];
  }
  if (!picked.delete(id)) picked.add(id);
  return id;
}
