import {clearLibraryMemory, createLibraryStore, libraryScope, type LibraryStore} from "./prompt-library"

// One library for the page; localStorage only when the page is served from this computer, and this tab's memory on a shared server.
export const promptLibraryStore: LibraryStore = createLibraryStore(libraryScope(window.location.hostname))

/** The next person at a shared server starts with an empty library. */
export function clearPromptLibraryOnSignOut() {
  clearLibraryMemory()
}
