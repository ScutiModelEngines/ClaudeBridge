import assert from "node:assert/strict";
import test from "node:test";
import {renderMarkdown} from "../web/markdown.mjs";

test("renders the structure and inline formatting of chat replies", () => {
  const html = renderMarkdown([
    "## Summary",
    "",
    "> Read the **_notes_** and [guide](https://example.com/guide).",
    "",
    "3. First item",
    "   - Nested item with `inline code`",
    "",
    "| Model | State |",
    "| --- | --- |",
    "| Claude | ~~Idle~~ Ready |",
    "",
    "---",
    "",
    "~~~html",
    "<div>Code example</div>",
    "~~~",
  ].join("\n"));

  assert.match(html, /<h2>Summary<\/h2>/);
  assert.match(html, /<blockquote>\s*<p>Read the <strong><em>notes<\/em><\/strong>/);
  assert.match(html, /<a href="https:\/\/example\.com\/guide">guide<\/a>/);
  assert.match(html, /<ol start="3">\s*<li>First item\s*<ul>/);
  assert.match(html, /<code>inline code<\/code>/);
  assert.match(html, /<table>\s*<thead>[\s\S]*<th>Model<\/th>[\s\S]*<td><s>Idle<\/s> Ready<\/td>/);
  assert.match(html, /<hr>/);
  assert.match(html, /<pre><code class="language-html">&lt;div&gt;Code example&lt;\/div&gt;/);
});

test("renders an unfinished stream and its completed Markdown", () => {
  const partial = "## Example\n\n~~~text\nline one";
  assert.match(renderMarkdown(partial), /<pre><code class="language-text">line one<\/code><\/pre>/);
  assert.match(renderMarkdown(partial + "\n~~~\n\n**Done**"), /<\/pre>\s*<p><strong>Done<\/strong><\/p>/);
});

test("escapes raw HTML and keeps image descriptions local", () => {
  const html = renderMarkdown([
    "<figure>Example</figure>",
    "",
    "![Chart <draft>](https://example.com/chart.png)",
    "",
    "[Local file](file:///example.txt)",
  ].join("\n"));

  assert.match(html, /&lt;figure&gt;Example&lt;\/figure&gt;/);
  assert.match(html, /Chart &lt;draft&gt;/);
  assert.doesNotMatch(html, /<img\b|<a\b|chart\.png/);
});
