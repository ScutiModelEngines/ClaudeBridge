// The page has an opaque origin (sandbox) and this policy: it can run its own code, but reaches no network and no bridge.
const policy = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
  + "font-src data:; media-src data: blob:; form-action 'none'"
const base = "body{margin:16px;font:15px/1.5 system-ui,sans-serif;overflow-wrap:break-word}pre{white-space:pre-wrap}svg{max-width:100%;height:auto}"
const report = "new ResizeObserver(()=>parent.postMessage({artifactHeight:"
  + "document.documentElement.getBoundingClientRect().height},'*')).observe(document.documentElement)"

export const artifactPage = (code: string) =>
  `<!doctype html><meta http-equiv="Content-Security-Policy" content="${policy}"><meta charset="utf-8">`
  + `<style>${base}</style><script>${report}</script>${code}`

/** The height a page asked for, within what fits in a chat; null for any other message. */
export function artifactHeight(data: unknown): number | null {
  const height = (data as {artifactHeight?: unknown} | null)?.artifactHeight
  return typeof height === "number" && Number.isFinite(height) ? Math.min(640, Math.max(80, Math.ceil(height))) : null
}
