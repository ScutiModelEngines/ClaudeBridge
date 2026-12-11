import MarkdownIt from "./vendor/markdown-it-15.0.3.min.mjs";

const markdown = new MarkdownIt({html: false});

// Keep image descriptions without fetching model-supplied URLs.
markdown.renderer.rules.image = (tokens, index, options, env, renderer) =>
  markdown.utils.escapeHtml(renderer.renderInlineAsText(tokens[index].children, options, env));

export function renderMarkdown(text) {
  return markdown.render(text);
}
