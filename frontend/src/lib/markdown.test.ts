import {expect, test} from "vitest"
import {renderMarkdown} from "./markdown"
import {emptyFenceOffset, fenceEnd, fenceStart, openingFenceOffset, orphanedFenceOffsets, toMarkdown, toPromptText} from "./prompt-fences"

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

  expect(html).toMatch(/<h2>Summary<\/h2>/);
  expect(html).toMatch(/<blockquote>\s*<p>Read the <strong><em>notes<\/em><\/strong>/);
  expect(html).toMatch(/<a href="https:\/\/example\.com\/guide" target="_blank" rel="noopener noreferrer">guide<\/a>/);
  expect(html).toMatch(/<ol start="3">\s*<li>First item\s*<ul>/);
  expect(html).toMatch(/<code>inline code<\/code>/);
  expect(html).toMatch(/<table>\s*<thead>[\s\S]*<th>Model<\/th>[\s\S]*<td><s>Idle<\/s> Ready<\/td>/);
  expect(html).toMatch(/<hr>/);
  expect(html).toMatch(/<pre><code class="language-html">&lt;div&gt;Code example&lt;\/div&gt;/);
});

test("renders an unfinished stream and its completed Markdown", () => {
  const partial = "## Example\n\n~~~text\nline one";
  expect(renderMarkdown(partial)).toMatch(/<pre><code class="language-text">line one<\/code><\/pre>/);
  expect(renderMarkdown(partial + "\n~~~\n\n**Done**")).toMatch(/<\/pre>\s*<p><strong>Done<\/strong><\/p>/);
});

test("escapes raw HTML and keeps image descriptions local", () => {
  const html = renderMarkdown([
    "<figure>Example</figure>",
    "",
    "![Chart <draft>](https://example.com/chart.png)",
    "",
    "[Local file](file:///example.txt)",
  ].join("\n"));

  expect(html).toMatch(/&lt;figure&gt;Example&lt;\/figure&gt;/);
  expect(html).toMatch(/Chart &lt;draft&gt;/);
  expect(html).not.toMatch(/<img\b|<a\b|chart\.png/);
});

test("compact composer fences round-trip through Markdown drafts", () => {
  const text = "Intro\n```\n\n```\n```\n  first\n\nsecond\n```\nAfter";
  const compact = toPromptText(text);
  expect(compact).toEqual(`Intro\n${fenceStart}${fenceEnd}\n${fenceStart}  first\n\nsecond${fenceEnd}\nAfter`);
  expect(toMarkdown(compact)).toEqual(text);

  const raw = "```js\nconst value = 1;\n```\n```\n```\n```text\nunfinished";
  expect(toPromptText(raw)).toEqual(raw);
});

test("typing a fence opens a compact block only on a prose line", () => {
  expect(openingFenceOffset("```", 3)).toEqual(0);
  expect(openingFenceOffset("Intro\n```\nAfter", 9)).toEqual(6);
  expect(openingFenceOffset("word ```", 8)).toEqual(-1);
  expect(openingFenceOffset("```suffix", 3)).toEqual(-1);
  expect(openingFenceOffset("```js\ncode\n```", 14)).toEqual(-1);
  expect(openingFenceOffset(`${fenceStart}code\n\`\`\`\nmore${fenceEnd}`, 9)).toEqual(-1);
});

test("Backspace can remove an empty fence without removing neighbouring text", () => {
  const text = `Intro\n${fenceStart}${fenceEnd}\nAfter`;
  expect(emptyFenceOffset(text, 7)).toEqual(6);
  expect(emptyFenceOffset(text, 8)).toEqual(6);
  expect(emptyFenceOffset(`${fenceStart}code${fenceEnd}`, 1)).toEqual(-1);
  expect(orphanedFenceOffsets(`${fenceStart}code\n${fenceStart}kept${fenceEnd}\n${fenceEnd}`)).toEqual([13, 0]);
});
