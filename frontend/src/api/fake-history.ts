import type { Event } from "./types";
import { rows, demoArtifact, demoImage, demoImageTool, filePath, permissionInput, usage, context, todos } from "./fake-data";
import { now, turn, tool, result, status } from "./fake-events";

export function scriptedHistory(preview: string) {
  const events: Event[] = [
    { type: "session", ...rows.demo },
    turn("user-1", "user", "Show the active provider and last request cost in the session footer. Keep the footer readable when the window gets narrow.", "9:41 AM"),
    turn("assistant-1", "assistant", "I’ll trace where `session.append` records usage, then update the footer from the same session data.\n\n- **Provider** comes from the active session.\n- **Last cost** stays blank until a request reports cost.", "9:41 AM"),
  ];
  const tools: [ReturnType<typeof tool>, ReturnType<typeof result>][] = [
    [tool("powershell", "PowerShell", { command: "Get-ChildItem .\\mods\\provider-picker\\hooks -Name" }), result("powershell", "band.ts\nbridge.ts\nmodel.ts\nprovider.ts")],
    [tool("bash", "Bash", { command: "rg -n 'session\\.append|lastCost' mods/provider-picker/hooks" }), result("bash", "mods/provider-picker/hooks/model.ts:91:  session.append(record);\nmods/provider-picker/hooks/band.ts:124:  const lastCost = usage.lastCost;")],
  ];
  if (preview === "tools")
    for (const id of ["bash-error", "bash-error-2", "bash-error-3"])
      tools.push([tool(id, "Bash", { command: "jq '.usage' samples/session.json" }), result(id, "/usr/bin/bash: line 1: jq: command not found", true)]);
  tools.push([
    tool("edit", "Edit", {
      file_path: filePath,
      old_string: "const model = session.model;\nconst label = model;\nreturn renderFooter(label, usage);",
      new_string: "const model = session.model;\nconst label = session.provider + ' · ' + model;\nusage.lastCost ??= '—';\nreturn renderFooter(label, usage);",
    }),
    result("edit", "Updated band.ts"),
  ]);
  if (preview === "diffs")
    tools.push([
      tool("write", "Write", {
        file_path: "mods/provider-picker/hooks/format-cost.ts",
        content: "export function formatCost(value?: number) {\n  return value == null ? '—' : '$' + value.toFixed(3);\n}",
      }),
      result("write", "Created format-cost.ts"),
    ]);
  tools.push([
    tool("demo-image", demoImageTool, { prompt: "An illustrated mountain landscape at sunset" }),
    result("demo-image", [{ type: "text", text: "Image generated for the demo." }]),
  ]);
  for (const [entry, output] of tools) {
    events.push({
      type: "message",
      message_id: "assistant-tool-" + entry.tool_use_id,
      role: "assistant",
      blocks: [{ type: "tool_use", id: entry.tool_use_id, name: entry.name, input: entry.input }],
    }, entry, output);
  }
  events.push({
    type: "media",
    tool_use_id: "demo-image",
    name: demoImageTool,
    file: demoImage,
  });
  events.push(
    turn("user-2", "user", "When it wraps, keep the model and effort together.", "9:44 AM"),
    turn("assistant-2", "assistant", "Updated the footer to keep **model and effort** together. Provider and last cost can wrap to the next row.\n\n" + demoArtifact, "9:44 AM"),
    { type: "usage", ...usage },
    { type: "context", ...context, compacted_at: now() - 12 * 60 },
    status("idle")
  );
  if (preview === "todo") events.push({ type: "todos", items: todos });
  if (preview === "permission")
    events.push(
      status("waiting_permission"),
      {
        type: "permission_request",
        request_id: "demo-permission",
        name: "PowerShell",
        input: permissionInput,
        description: "Check the working copy for whitespace errors.",
        suggestions: [{ type: "addRules" }],
      }
    );
  if (preview === "provider")
    events.push({ type: "error", code: "provider_unavailable", text: "Provider unavailable. Codex is temporarily down." }, status("error"));
  else
    events.push({
      type: "notice",
      level: "limit",
      text: "Approaching weekly usage limit",
      resets_at: "2026-12-11T15:00:00+08:00",
    });
  return events;
}

