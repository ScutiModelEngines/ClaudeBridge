import type { Attachment, MessageBlock } from "../api/types";
import type { SessionMessage } from "../store/types";

export const withoutAttachmentNote = (text: string): string =>
  text.replace(/(?:^|\n\n)\[Attached: [^\n]*\]$/, "");

const blocksOf = (message: SessionMessage): MessageBlock[] => (message.blocks ?? []).filter(Boolean);

export function textOf(message: SessionMessage): string {
  const blocks = blocksOf(message);
  const attached = blocks.some((block) => block.type === "attachment");
  return blocks.filter((block) => block.type === "text")
    .map((block) => attached ? withoutAttachmentNote(block.text ?? "") : block.text ?? "").join("\n\n");
}

export const fileOf = (block: MessageBlock): Attachment & {media_type?: string} => block.data !== undefined
  ? {name: block.name ?? "", type: block.media_type, data: block.data}
  : {name: block.name ?? "", text: block.text ?? ""};

export const filesOf = (message: SessionMessage): Attachment[] =>
  blocksOf(message).filter((block) => block.type === "attachment").map(fileOf);
