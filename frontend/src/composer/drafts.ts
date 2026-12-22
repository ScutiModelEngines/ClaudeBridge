// Unsent text per session, kept in sessionStorage so a reload does not lose it.
export function useDraftStore(fake: boolean) {
  const prefix = fake ? "bridge-demo-draft:" : "bridge-draft:"
  const drafts = new Map<string, string>()
  const sending = new Map<string, string>()

  function read(id: string | null): string {
    if (id === null) return ""
    const kept = drafts.get(id)
    if (kept !== undefined) return kept
    try { return sessionStorage.getItem(prefix + id) ?? "" } catch { return "" }
  }
  function persist(id: string | null, text: string | undefined) {
    if (id === null) return
    const value = [sending.get(id), text].filter(Boolean).join("\n")
    try {
      if (value) sessionStorage.setItem(prefix + id, value)
      else sessionStorage.removeItem(prefix + id)
    } catch { /* the in-memory draft still works */ }
  }
  function drop(id: string) {
    drafts.delete(id)
    sending.delete(id)
    persist(id, "")
  }
  return {drafts, sending, read, persist, drop}
}
