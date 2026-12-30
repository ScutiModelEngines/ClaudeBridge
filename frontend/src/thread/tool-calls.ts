import type { MessageBlock } from "../api/types";
import type { ToolRecord } from "../store/types";
import type { CardNode } from "./types";

export interface Call { toolId: string; info?: ToolRecord; block: MessageBlock }

export function resolvedTool(block: MessageBlock, info?: ToolRecord): Record<string, unknown> {
  // A streamed tool event can arrive before the assistant block supplies all its arguments.
  const partial = block.input as object | undefined;
  const input = partial && info?.input ? {...info.input as object, ...partial} : info?.input ?? partial;
  return {...block, ...info, input};
}

const signatures = new WeakMap<MessageBlock, {info?: ToolRecord; signature: string}>();

function signatureOf({block, info}: Call): string {
  let cached = signatures.get(block);
  if (!cached || cached.info !== info) {
    const tool = resolvedTool(block, info);
    cached = {info, signature: String(tool.name ?? "") + JSON.stringify(tool.input ?? null)};
    signatures.set(block, cached);
  }
  return cached.signature;
}

// One card per run of identical calls (same tool, same input): it shows the last call's result and a ×N count.
export function cardsFor(calls: Call[]): CardNode[] {
  const cards: CardNode[] = [];
  let previous = "";
  for (const call of calls) {
    const signature = signatureOf(call);
    const last = cards[cards.length - 1];
    if (last && signature === previous) {
      last.calls ??= [{kind: "call", key: last.key, id: last.key, status: callStatus(last.info)}];
      last.calls.push({kind: "call", key: call.toolId, id: call.toolId, status: callStatus(call.info)});
      last.info = call.info;
      last.block = call.block;
      last.repeat++;
    } else cards.push({kind: "card", key: call.toolId, info: call.info, block: call.block, repeat: 1});
    previous = signature;
  }
  return cards;
}

export function callStatus(info?: ToolRecord) {
  return !info ? "Unknown" : info.is_error ? "Failed" : info.complete ? "Complete" : "Running";
}

const toolKinds: [string[], string, string][] = [
  [["Bash", "PowerShell"], "ran", "command"], [["Edit", "Write"], "edited", "file"], [["Read"], "read", "file"]];

export function runSummary(names: string[]): string {
  const known = toolKinds.map(([tools, verb, noun]): [string, string, number] =>
    [verb, noun, names.filter((name) => tools.includes(name)).length]);
  known.push(["used", "tool", names.length - known.reduce((sum, [, , count]) => sum + count, 0)]);
  const text = known.filter(([, , count]) => count)
    .map(([verb, noun, count]) => verb + (count === 1 ? " a " + noun : " " + count + " " + noun + "s")).join(", ");
  return text ? text[0].toUpperCase() + text.slice(1) : "Thought process";
}
