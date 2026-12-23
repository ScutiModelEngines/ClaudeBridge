import type {SessionRow} from "../api/types"
import type {Store, StoreState} from "../store/types"

/** A chat that has sent nothing yet. It has no tab; the "+" button and the session list lead back to it. */
export function isNewChat(row: SessionRow, state: StoreState): boolean {
  return row.claude_session_id === null && ["idle", "stopped"].includes(row.state) && !state.byId[row.id]?.messages.length
}

export const isNewChatId = (id: string | null, state: StoreState): boolean =>
  state.sessions.some((row) => row.id === id && isNewChat(row, state))

export const tabSessions = (state: StoreState): SessionRow[] => state.sessions.filter((row) => !isNewChat(row, state))

/** Goes back to the waiting new chat, else asks for the settings of a new one. */
export function openNewChat(store: Store, ask: () => void) {
  const waiting = store.state.sessions.find((row) => row.id !== store.state.activeId && isNewChat(row, store.state))
  if (waiting) store.actions.select(waiting.id)
  else ask()
}
