import {ref} from "vue"

/** Where the caret sat in the message box, kept while a dialog has the focus. */
export interface SavedSelection {
  session: string | null
  start: number
  end: number
}

const selection = ref<SavedSelection | null>(null)

export function saveSelection(session: string | null, start: number, end: number) {
  selection.value = {session, start, end}
}

export function savedSelectionFor(session: string | null): SavedSelection | null {
  const saved = selection.value
  return saved && saved.session === session ? saved : null
}

export function clearSelection() {
  selection.value = null
}
