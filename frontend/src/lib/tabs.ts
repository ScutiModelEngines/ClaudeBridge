export function nextTab(current: string, keys: readonly string[], key: string): string | null {
  const index = keys.indexOf(current);
  if (index < 0) return null;
  if (key === "ArrowRight") return keys[(index + 1) % keys.length];
  if (key === "ArrowLeft") return keys[(index - 1 + keys.length) % keys.length];
  if (key === "Home") return keys[0];
  if (key === "End") return keys[keys.length - 1];
  return null;
}
