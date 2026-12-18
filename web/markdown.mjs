import MarkdownIt from "./vendor/markdown-it-15.0.3.min.mjs";

const markdown = new MarkdownIt({html: false});

// Links always open in a new browser tab.
markdown.renderer.rules.link_open = (tokens, index, options, env, self) => {
  tokens[index].attrSet("target", "_blank");
  tokens[index].attrSet("rel", "noopener noreferrer");
  return self.renderToken(tokens, index, options);
};

// Keep image descriptions without fetching model-supplied URLs.
markdown.renderer.rules.image = (tokens, index, options, env, renderer) =>
  markdown.utils.escapeHtml(renderer.renderInlineAsText(tokens[index].children, options, env));

export function renderMarkdown(text) {
  return markdown.render(text);
}
