import {nextTick} from "vue"
import type {Store} from "../../store/types"
import {useDialogs} from "../../ui/dialogs"
import {copy, fieldCommands, pasteIntoPrompt, promptCommands} from "./context-text"
import type {Command} from "./menu-item"

// Fallback commands by where the click landed. They drive the other areas through their ids and classes.
// Tabs, session rows and folder headers are not here: the shell passes its own items.
const TARGETS = [
  ".chat-name-bar", ".tool-card", ".diff-card", ".message", "#prompt",
  ".tile", "#chat-search", "#permission", ".live", ".jump-latest",
  "#banner", ".status-band", ".footer-line", ".composer", ".waiting-list li",
  ".session-search-row", ".session-list", "#side-panel-tabs", ".side-panel-header", ".side-panel-footer",
  ".session-section", ".env-section", ".context-section", ".panel-accordion > summary", ".panel-accordion",
  ".mcp-row", "#mcp-page", ".connections-item", ".connections-card", "#providers-page",
  "#welcome", ".welcome-card", ".tab-list", ".tabs",
  "dialog[open]", "#thread", "#history", ".dock", ".conversation", ".topbar",
  "#side-panel", ".menu", ".app", "input, textarea",
].join(", ")

const find = <T extends HTMLElement = HTMLButtonElement>(selector: string, root: ParentNode = document) =>
  root.querySelector<T>(selector)
const click = (selector: string, root: ParentNode = document) => find(selector, root)?.click()
const press = (label: string, selector: string, root: ParentNode = document): Command => {
  const button = find(selector, root)
  return [label, () => button?.click(), !button || button.disabled || button.hidden]
}
const buttonLabel = (button: HTMLButtonElement) => button.getAttribute("aria-label") || button.textContent?.trim() || "Action"
const buttons = (root: ParentNode): Command[] => [...root.querySelectorAll("button")].filter((button) => !button.hidden)
  .map((button) => [buttonLabel(button), () => button.click(), button.disabled])

export function contextCommands(target: Element, store: Store): {anchor: HTMLElement; commands: Command[]} | null {
  const anchor = target.closest<HTMLElement>(TARGETS)
  if (!anchor) return null
  const dialogs = useDialogs()
  const panel = (mode: "sessions" | "activity") => async () => {
    store.actions.setPanelOpen(true)
    await nextTick()
    click(`#${mode}-tab`)
  }
  const searchSessions = async () => {
    await panel("sessions")()
    find<HTMLInputElement>("#session-search")?.focus()
  }
  const report = (kind: string) => () => dialogs.open("info", kind)
  const newTab = (label = "New tab"): Command[] => find<HTMLElement>("#welcome:not([hidden])")
    ? [] : [[label, () => dialogs.open("new-session")]]
  const search = () => press("Search this chat", "#chat-search-button")
  const rename = (label: string) => press(label, "#chat-rename")
  const closeTab = () => press("Close tab", "#action-end")
  const settings: Command = ["Settings", () => dialogs.open("settings")]
  const mcp: Command = ["MCP servers", () => dialogs.open("mcp")]
  const connections: Command = ["Connections", () => dialogs.open("connections")]
  const reloadMcp: Command = ["Reload servers", mcp[1]]
  const reloadConnections: Command = ["Reload connections", connections[1]]
  const panelViews = (): Command[] => [["Show sessions", panel("sessions")], ["Show activity", panel("activity")]]
  const section = (details: HTMLDetailsElement): Command =>
    [details.open ? "Collapse section" : "Expand section", () => click(":scope > summary", details)]

  const is = (selector: string) => anchor.matches(selector)
  let commands: Command[]
  if (is("#prompt")) {
    const id = store.state.activeId
    commands = promptCommands(anchor as HTMLTextAreaElement, () => store.state.activeId === id)
  } else if (is("input, textarea")) {
    commands = fieldCommands(anchor as HTMLInputElement)
  } else if (is(".tab-list, .tabs")) {
    commands = [...newTab(), search(), ...panelViews()]
  } else if (is(".chat-name-bar")) {
    commands = [rename("Rename chat"), ...newTab(), closeTab(), search()]
  } else if (is(".tile")) {
    commands = [press("Preview attachment", ".tile-preview", anchor),
      ...(find(".tile-remove", anchor) ? [press("Remove attachment", ".tile-remove", anchor)] : [])]
  } else if (is("#chat-search")) {
    commands = [press("Previous match", "#chat-match-previous"), press("Next match", "#chat-match-next"),
      press("Close search", "#chat-search-close")]
  } else if (is("#permission")) {
    const command = find<HTMLElement>("pre", anchor)?.textContent ?? ""
    commands = [press("Allow", '[data-permission="allow"]', anchor), press("Allow always", '[data-permission="always"]', anchor),
      press("Deny", '[data-permission="deny"]', anchor),
      ...(command ? [["Copy command", () => copy(command)] as Command] : [])]
  } else if (is(".live")) {
    commands = [[(anchor as HTMLDetailsElement).open ? "Collapse tasks" : "Expand tasks", () => click(":scope > summary", anchor)],
      ["Analytics", report("analytics")]]
  } else if (is(".jump-latest")) {
    commands = [["Jump to latest", () => anchor.click()]]
  } else if (is("#banner")) {
    const title = find<HTMLElement>("#banner-title")?.textContent
    const detail = find<HTMLElement>("#banner-copy")?.textContent
    commands = [press("Dismiss notice", "#dismiss-banner")]
    if (title) commands.push(["Copy notice", () => copy([title, detail].filter(Boolean).join(" "))])
  } else if (is(".status-band")) {
    commands = [press("Toggle session details", "#session-status-toggle"), ["Analytics", report("analytics")],
      ["Review", report("review")], ["Audit", report("audit")], ["Board", report("board")]]
  } else if (is(".footer-line")) {
    commands = ["provider", "model", "effort", "mode"].map((name) =>
      press((name === "mode" ? "Permission mode" : name[0].toUpperCase() + name.slice(1)) + " options", `#${name}-button`))
  } else if (is(".composer")) {
    const prompt = find<HTMLTextAreaElement>("#prompt")
    commands = [["Focus message", () => prompt?.focus()], ["Attach file", () => click("#file-input")],
      ["Slash commands", () => click("#show-slash")],
      ["Paste into message", () => prompt ? pasteIntoPrompt(prompt) : undefined, !prompt || prompt.disabled]]
  } else if (is(".waiting-list li")) {
    commands = buttons(anchor)
    const text = find<HTMLElement>(".waiting-text", anchor)?.textContent
    if (text) commands.push(["Copy queued message", () => copy(text)])
  } else if (is(".tool-card, .diff-card")) {
    const toggle = find(".card-toggle", anchor)
    const all = (selector: string, gap: string) => [...anchor.querySelectorAll(selector)].map((node) => node.textContent).join(gap)
    const diff = all(".diff-row code", "\n")
    const output = all(".card-body pre", "\n\n")
    commands = toggle ? [[toggle.getAttribute("aria-expanded") === "true" ? "Collapse tool call" : "Expand tool call", () => toggle.click()]] : []
    if (diff || output) commands.push([diff ? "Copy diff" : "Copy tool details", () => copy(diff || output)])
  } else if (is(".message")) {
    const selection = getSelection()
    commands = selection?.toString() && anchor.contains(selection.anchorNode) ? [["Copy selection", () => copy(selection.toString())]] : []
    const actions = find<HTMLElement>(".msg-actions", anchor)
    if (actions) commands.push(...buttons(actions))
    if (!commands.length) commands.push(["Copy message", () => copy(find<HTMLElement>(".message-markdown", anchor)?.textContent ?? "")])
  } else if (is("#thread, #history")) {
    commands = [search(), press("Jump to latest", "#jump-latest"),
      ["Collapse tool calls", () => document.querySelectorAll<HTMLButtonElement>("#history .card-toggle[aria-expanded=true]").forEach((toggle) => toggle.click())],
      ...newTab()]
  } else if (is(".dock")) {
    commands = [["Focus message", () => find<HTMLTextAreaElement>("#prompt")?.focus()], search(),
      ["Analytics", report("analytics")], ...newTab(), closeTab()]
  } else if (is(".topbar")) {
    commands = [...newTab(), search(), ...panelViews(), settings]
  } else if (is(".side-panel-header, #side-panel-tabs, #side-panel")) {
    commands = [...panelViews(), ...newTab("New session"), ["Search sessions", searchSessions],
      ["Close panel", () => store.actions.setPanelOpen(false)]]
  } else if (is(".session-search-row, .session-list")) {
    commands = [...newTab("New session"), ["Search sessions", searchSessions],
      press("Select all sessions", "#sessions-select-all"), press("Clear selection", "#sessions-clear"),
      press("Delete selected sessions", "#sessions-delete")]
  } else if (is(".side-panel-footer")) {
    commands = [press("Update ClaudeBridge", ".update-bridge", anchor), press("Restart bridge", ".restart-bridge", anchor),
      press("Stop bridge", ".stop-bridge", anchor), ...panelViews()]
  } else if (is(".session-section, .env-section, .context-section")) {
    const details = find<HTMLDetailsElement>(".panel-accordion", anchor)
    commands = details ? [section(details)] : []
    if (is(".context-section")) commands.push(press("Compact now", "#compact-now"))
    commands.push(...panelViews())
  } else if (is(".panel-accordion > summary, .panel-accordion")) {
    const details = anchor.closest("details")
    commands = details ? [section(details)] : []
    if (details?.dataset.section === "context") commands.push(press("Compact now", "#compact-now"))
  } else if (is(".mcp-row")) {
    const input = find<HTMLInputElement>('input[role="switch"]', anchor)
    commands = input ? [[input.checked ? "Disable server" : "Enable server", () => input.click()]] : []
    commands.push(reloadMcp, ["Back to chat", () => dialogs.close("mcp")], connections, settings)
  } else if (is("#mcp-page")) {
    commands = [reloadMcp, ["Back to chat", () => dialogs.close("mcp")], connections, settings]
  } else if (is(".connections-item")) {
    commands = [["Open provider", () => anchor.click()], reloadConnections, ["Back to chat", () => dialogs.close("connections")], mcp]
  } else if (is(".connections-card")) {
    commands = [...buttons(anchor), reloadConnections, ["Back to chat", () => dialogs.close("connections")]]
  } else if (is("#providers-page")) {
    commands = [reloadConnections, ["Back to chat", () => dialogs.close("connections")], mcp, settings]
  } else if (is("#welcome, .welcome-card")) {
    commands = [press("Start session", "#start-session", anchor), press("New session", '.mode-switch [data-mode="new"]', anchor),
      press("Continue a conversation", '.mode-switch [data-mode="resume"]', anchor), settings, mcp, connections,
      press("Check for update", ".welcome .update-bridge"), press("Restart bridge", ".welcome .restart-bridge"),
      press("Stop bridge", ".welcome .stop-bridge")]
  } else if (is("dialog[open]")) {
    commands = dialogCommands(anchor)
  } else if (is(".conversation")) {
    commands = [rename("Rename chat"), search(), ...newTab(), closeTab()]
  } else if (is(".menu")) {
    commands = [["Close menu", () => anchor.hidePopover()]]
  } else {
    commands = [...newTab(), search(), ...panelViews(), settings, mcp, connections]
  }
  return {anchor, commands}
}

function dialogCommands(dialog: HTMLElement): Command[] {
  if (dialog.id === "attachment-preview") return [press("Download", "#attachment-preview-download"),
    press("Close", 'button[type="submit"]', dialog)]
  const cancel = find("[data-close], [data-dismiss]", dialog)
  if (dialog.id === "workflow-dialog") return [press("Add task", 'form[data-add] button[type="submit"]', dialog),
    ["Close", () => cancel?.click()]]
  const submit = find('button[type="submit"]', dialog)
  const commands: Command[] = cancel ? [["Cancel", () => cancel.click(), cancel.disabled]] : []
  if (submit) {
    const label = dialog.id === "end-session" ? "Close session"
      : dialog.id === "confirm-action" ? submit.textContent?.trim() || "Confirm"
      : dialog.id === "new-session" ? "Start session" : "Save"
    commands.push([label, () => submit.click(), submit.disabled])
  }
  return commands.length ? commands : buttons(dialog)
}
