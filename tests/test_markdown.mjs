import assert from "node:assert/strict";
import test from "node:test";
import {renderMarkdown} from "../web/markdown.mjs";
import {emptyFenceOffset, fenceEnd, fenceStart, openingFenceOffset, orphanedFenceOffsets, toMarkdown, toPromptText} from "../web/prompt-fences.mjs";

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
  assert.match(html, /<a href="https:\/\/example\.com\/guide" target="_blank" rel="noopener noreferrer">guide<\/a>/);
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

test("compact composer fences round-trip through Markdown drafts", () => {
  const text = "Intro\n```\n\n```\n```\n  first\n\nsecond\n```\nAfter";
  const compact = toPromptText(text);
  assert.equal(compact, `Intro\n${fenceStart}${fenceEnd}\n${fenceStart}  first\n\nsecond${fenceEnd}\nAfter`);
  assert.equal(toMarkdown(compact), text);

  const raw = "```js\nconst value = 1;\n```\n```\n```\n```text\nunfinished";
  assert.equal(toPromptText(raw), raw);
});

test("typing a fence opens a compact block only on a prose line", () => {
  assert.equal(openingFenceOffset("```", 3), 0);
  assert.equal(openingFenceOffset("Intro\n```\nAfter", 9), 6);
  assert.equal(openingFenceOffset("word ```", 8), -1);
  assert.equal(openingFenceOffset("```suffix", 3), -1);
  assert.equal(openingFenceOffset("```js\ncode\n```", 14), -1);
  assert.equal(openingFenceOffset(`${fenceStart}code\n\`\`\`\nmore${fenceEnd}`, 9), -1);
});

test("Backspace can remove an empty fence without removing neighbouring text", () => {
  const text = `Intro\n${fenceStart}${fenceEnd}\nAfter`;
  assert.equal(emptyFenceOffset(text, 7), 6);
  assert.equal(emptyFenceOffset(text, 8), 6);
  assert.equal(emptyFenceOffset(`${fenceStart}code${fenceEnd}`, 1), -1);
  assert.deepEqual(orphanedFenceOffsets(`${fenceStart}code\n${fenceStart}kept${fenceEnd}\n${fenceEnd}`), [13, 0]);
});
