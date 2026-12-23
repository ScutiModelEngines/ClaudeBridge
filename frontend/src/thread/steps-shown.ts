import {ref} from "vue"

const KEY = "bridge-ui-steps"

function saved() {
  try { return localStorage.getItem(KEY) !== "hidden" } catch { return true }
}

/** Whether the steps show beside the answers, for every turn in this browser. */
export const stepsShown = ref(saved())

export function showSteps(shown: boolean) {
  stepsShown.value = shown
  try { localStorage.setItem(KEY, shown ? "shown" : "hidden") } catch { /* private mode */ }
}
