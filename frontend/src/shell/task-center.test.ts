import {test, expect} from "vitest"
import {jobs, phase} from "./task-center"
import {matchesBinding, bindingFromEvent} from "./shortcuts"
import type {SessionRow, WorkflowTask} from "../api/types"

test("workflow children appear once and live approval takes precedence", () => {
  const rows = [{id:"p", state:"idle"}, {id:"c", state:"waiting_permission"}] as SessionRow[]
  const tasks = [{session_id:"c", status:"running"}, {session_id:null, status:"pending"}] as WorkflowTask[]
  const result = jobs(rows, new Map([["p",tasks]]))
  expect(result.map(phase)).toEqual(["Needs attention","Queued","Finished"])
  expect(result[0].owner).toBe("p")
  expect(result[0].session?.id).toBe("c")
})

test("shortcuts match the captured combination only", () => {
  const event = new KeyboardEvent("keydown", {key:"g", altKey:true})
  const binding = bindingFromEvent(event)!
  expect(matchesBinding(binding,event)).toBe(true)
  expect(matchesBinding(binding,new KeyboardEvent("keydown",{key:"g"}))).toBe(false)
})
