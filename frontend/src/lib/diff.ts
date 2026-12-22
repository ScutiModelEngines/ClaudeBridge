export type DiffRow = [before: number | "", after: number | "", line: string, kind?: string];

export interface FileDiff {
  path: string;
  added: number;
  removed: number;
  rows: DiffRow[];
}

interface DiffInput {
  file_path?: unknown;
  old_string?: unknown;
  new_string?: unknown;
  content?: unknown;
}

function commandText(value: unknown): string | null {
  if (typeof value !== "object" || value === null) return null;
  const command = (value as {command?: unknown}).command;
  return typeof command === "string" && Object.keys(value).length === 1 ? command : null;
}

export function inputText(value: unknown): string {
  if (typeof value === "string") return value;
  const command = commandText(value);
  if (command !== null) return command;
  return value == null ? "" : JSON.stringify(value, null, 2) ?? "";
}

export function outputText(value: unknown): string {
  if (!Array.isArray(value)) return inputText(value);
  const blocks: unknown[] = value;
  return blocks.map((block) => {
    if (typeof block === "object" && block !== null && (block as {type?: unknown}).type === "text") {
      return String((block as {text?: unknown}).text ?? "");
    }
    return inputText(block);
  }).join("\n");
}

export function linesOf(value?: string | null): string[] {
  if (!value) return [];
  const lines = value.replace(/\r\n?/g, "\n").split("\n");
  if (lines[lines.length - 1] === "") lines.pop();
  return lines;
}

export function diffFor(name: string, input: unknown): FileDiff | null {
  if (!["Edit", "Write"].includes(name) || typeof input !== "object" || input === null) return null;
  const data = input as DiffInput;
  if (typeof data.file_path !== "string" || !data.file_path) return null;
  if (name === "Edit" && (typeof data.old_string !== "string" || typeof data.new_string !== "string")) return null;
  if (name === "Write" && typeof data.content !== "string") return null;
  const before = linesOf(typeof data.old_string === "string" ? data.old_string : undefined);
  const after = linesOf(name === "Write" ? data.content as string : data.new_string as string);
  let prefix = 0;
  let suffix = 0;
  while (prefix < Math.min(before.length, after.length) && before[prefix] === after[prefix]) prefix++;
  while (suffix < Math.min(before.length, after.length) - prefix
    && before[before.length - 1 - suffix] === after[after.length - 1 - suffix]) suffix++;
  const removed = before.slice(prefix, before.length - suffix);
  const added = after.slice(prefix, after.length - suffix);
  const rows: DiffRow[] = [];
  const first = Math.max(0, prefix - 3);
  const ending = Math.min(3, suffix);
  const oldCount = prefix - first + removed.length + ending;
  const newCount = prefix - first + added.length + ending;
  if (removed.length || added.length) {
    rows.push(["", "", "@@ -" + (oldCount ? first + 1 : first) + "," + oldCount
      + " +" + (newCount ? first + 1 : first) + "," + newCount + " @@"]);
    for (let i = first; i < prefix; i++) rows.push([i + 1, i + 1, "  " + before[i]]);
    removed.forEach((line, i) => rows.push([prefix + i + 1, "", "- " + line, "diff-del"]));
    added.forEach((line, i) => rows.push(["", prefix + i + 1, "+ " + line, "diff-add"]));
    for (let i = 0; i < ending; i++) {
      rows.push([prefix + removed.length + i + 1, prefix + added.length + i + 1,
        "  " + after[prefix + added.length + i]]);
    }
  }
  return {path: data.file_path, added: added.length, removed: removed.length, rows};
}
