import { API_BASE } from "../api/http";
import { renderMarkdown } from "../lib/markdown";
import { mediaTag } from "./media-tag";

const unescape = (text: string): string =>
  text.replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
const escape = (text: string): string =>
  text.replace(/&/g, "&amp;").replace(/"/g, "&quot;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

// Models link files they wrote as sandbox:/mnt/data/name or a bare relative path; route those to the session file API.
function localFileHref(href: string, sessionId: string | null): string | null {
  if (!sessionId || !href) return null;
  let path: string;
  if (href.startsWith("sandbox:")) path = href.slice("sandbox:".length);
  else if (href.startsWith("file:")) path = href.slice("file:".length);
  else if (/^[a-zA-Z]:[\\/]/.test(href) || /^(?![a-zA-Z][\w+.-]*:|#|\/\/)/.test(href)) path = href;
  else return null;
  try { path = decodeURI(path); } catch { /* keep the raw text */ }
  path = path.replace(/^\/+/, "");
  if (!path) return null;
  return API_BASE + "sessions/" + encodeURIComponent(sessionId) + "/file?path=" + encodeURIComponent(path);
}

// Only what the chat can draw; any other file keeps its description.
const shownFile = (path: string, sessionId: string | null): string | null =>
  mediaTag(path) || /\.html?$/i.test(path) ? localFileHref(path, sessionId) : null;

// The renderer escapes model HTML (html: false), so every tag matched here is one markdown-it wrote.
export function markdownHtml(text: string, sessionId: string | null, caret: boolean): string {
  // Each delta draws a streaming answer again, so pictures and artifacts wait for its end.
  let html = renderMarkdown(text, caret ? {} : {fileHref: (path) => shownFile(path, sessionId)})
    .replace(/<a href="([^"]*)"/g, (match, raw: string) => {
      const href = localFileHref(unescape(raw), sessionId);
      return href ? `<a href="${escape(href)}"` : match;
    })
    .replace(/<pre>/g, '<div class="markdown-code"><pre tabindex="0" aria-label="Code block">')
    .replace(/<\/pre>/g, '</pre><span class="copy-slot"></span></div>')
    .replace(/<table>/g, '<div class="markdown-table" tabindex="0" role="region" aria-label="Table"><table>')
    .replace(/<\/table>/g, "</table></div>");
  if (caret) {
    const mark = '<span class="caret" aria-hidden="true"></span>';
    html = /<\/p>\s*$/.test(html) ? html.replace(/<\/p>(\s*)$/, mark + "</p>$1") : html + mark;
  }
  return html;
}
