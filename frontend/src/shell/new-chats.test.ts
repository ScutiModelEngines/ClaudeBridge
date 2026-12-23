import {expect, test, vi} from "vitest"
import type {Store, StoreState} from "../store/types"
import {openNewChat, tabSessions} from "./new-chats"

const row = (id: string, state = "idle", saved: string | null = null) => ({id, state, claude_session_id: saved})
const state = (sessions: object[], byId = {}, activeId: string | null = null) => ({sessions, byId, activeId}) as unknown as StoreState

test("a chat gets its tab with its first message, and keeps it when saved, busy or failed", () => {
  const shown = tabSessions(state(
    [row("new"), row("sleeping", "stopped"), row("sent"), row("busy", "requesting"), row("failed", "error"), row("saved", "idle", "c1")],
    {new: {messages: []}, sent: {messages: [{}]}}))
  expect(shown.map(({id}) => id)).toEqual(["sent", "busy", "failed", "saved"])
})

test("the plus button returns to a waiting new chat, and asks when there is none or it is open", () => {
  const select = vi.fn()
  const ask = vi.fn()
  const press = (activeId: string) => openNewChat({state: state([row("new"), row("saved", "idle", "c1")], {}, activeId), actions: {select}} as unknown as Store, ask)
  press("saved")
  expect(select).toHaveBeenCalledWith("new")
  expect(ask).not.toHaveBeenCalled()
  press("new")
  expect(ask).toHaveBeenCalledOnce()
})
