import {reactive, ref} from "vue"
import type {SessionRow} from "../api/types"
import type {StoreState} from "../store/types"

export const stateLabels: Record<string, string> = {
  idle: "Idle", requesting: "Requesting", streaming: "Streaming",
  waiting_permission: "Awaiting permission", stopped: "Stopped", error: "Error",
}

// Finished runs nobody has looked at yet; the app's notification tracking fills this.
export const unread = reactive(new Set<string>())

export const attentionLabels = {permission: "needs permission", question: "has a question", done: "finished"} as const
export type Attention = keyof typeof attentionLabels | ""

export function attention(session: SessionRow, state: StoreState): Attention {
  if (session.state === "waiting_permission") {
    const name = state.byId[session.id]?.pendingPermission?.name
    return name === "AskUserQuestion" || (!name && session.asking) ? "question" : "permission"
  }
  return unread.has(session.id) ? "done" : ""
}

// Bumped by "Rename tab" menus; ChatNameBar starts renaming the active chat.
export const renameRequest = ref(0)
