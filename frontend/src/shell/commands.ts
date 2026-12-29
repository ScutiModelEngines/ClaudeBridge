import type {SessionMessage} from "../store/types"
import type {ProviderRow} from "../api/types"

export function markdown(messages: SessionMessage[]) {
  const sections: string[] = []
  for (const {role, blocks} of messages) {
    if (role !== "assistant" && role !== "user") continue
    const body = blocks?.map(block => {
      if (block.type === "text") return block.text
      if (["image", "document", "attachment"].includes(block.type))
        return "[Attachment: " + (block.name?.split(/[\\/]/).pop() || block.type) + "]"
    }).filter(Boolean).join("\n\n")
    if (body) sections.push("## " + (role === "user" ? "User" : "Assistant") + "\n\n" + body)
  }
  return sections.join("\n\n")
}

export function download(name: string, text: string, type: string) {
  const link = document.createElement("a")
  link.download = name
  link.href = URL.createObjectURL(new Blob([text], {type: type + ";charset=utf-8"}))
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}

export function report(providers: ProviderRow[], platform: string, status?: number, version?: unknown) {
  return JSON.stringify({
    schema: 1, collected: new Date().toISOString(),
    version: typeof version === "string" && /^\d+\.\d+\.\d+$/.test(version) ? version : null,
    platform: platform.match(/Windows|Android|Linux|Mac|iPhone|iPad/i)?.[0] ?? null,
    reachable: status == null ? null : status >= 200 && status < 300,
    status: status && status >= 100 && status <= 599 ? status : null,
    available: providers.filter(p => p.usable === true).length,
    unavailable: providers.filter(p => p.usable === false).length,
  }, null, 2)
}

export function matches(query: string, label: string, aliases = "") {
  const text = (label + " " + aliases).toLowerCase()
  return query.trim().toLowerCase().split(/\s+/).every(word => text.includes(word))
}
