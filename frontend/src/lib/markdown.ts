import MarkdownIt from "markdown-it";

/** What the chat can show in place; without it, pictures stay text and artifacts stay code. */
export interface MarkdownShow {
  /** Address of a file of the session, or null for any other address: those are never fetched. */
  fileHref: (path: string) => string | null;
}

const markdown = new MarkdownIt({html: false});
const escapeHtml = markdown.utils.escapeHtml;

markdown.renderer.rules.link_open = (tokens, index, options, _env, self) => {
  tokens[index].attrSet("target", "_blank");
  tokens[index].attrSet("rel", "noopener noreferrer");
  return self.renderToken(tokens, index, options);
};

// Keep image descriptions without fetching model-supplied URLs.
markdown.renderer.rules.image = (tokens, index, options, env, renderer) => {
  const alt = escapeHtml(renderer.renderInlineAsText(tokens[index].children ?? [], options, env));
  const path = String(tokens[index].attrGet("src") ?? "");
  const href = (env as Partial<MarkdownShow> | undefined)?.fileHref?.(path);
  return href ? `<span class="show-slot" data-href="${escapeHtml(href)}" data-path="${escapeHtml(path)}" data-title="${alt}"></span>` : alt;
};

const fence = markdown.renderer.rules.fence!;
markdown.renderer.rules.fence = (tokens, index, options, env, self) => {
  const artifact = /^(?:html|svg)\s+artifact\b\s*(.*)$/i.exec(tokens[index].info.trim());
  if (!artifact || !(env as Partial<MarkdownShow> | undefined)?.fileHref) return fence(tokens, index, options, env, self);
  return `<div class="show-slot" data-code="${escapeHtml(tokens[index].content)}" data-title="${escapeHtml(artifact[1])}"></div>\n`;
};

export function renderMarkdown(text: string, show: Partial<MarkdownShow> = {}): string {
  return markdown.render(text, show);
}
