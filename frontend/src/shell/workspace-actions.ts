function action(id: string, label: string, icon: string, alias: string) {
  return {id, label, icon, alias, run: () => { window.dispatchEvent(new Event("bridge:" + id)) }}
}

export const workspaceActions = [
  action("global-search", "Search all chats", "search", "find conversations history"),
  action("tasks", "Task center", "list", "background activity sessions"),
  action("failover", "Provider failover", "plug", "fallback routing"),
]

export const chatActions = [
  action("changes", "View changes", "edit", "files edits diff"),
  action("handoff", "Hand off session", "fork", "handoff transfer model"),
  action("compare", "Compare answers", "copy", "compare models responses"),
  action("recovery", "Recover session", "retry", "interrupted resume"),
]
