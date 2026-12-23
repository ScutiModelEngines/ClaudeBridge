const SVG = "http://www.w3.org/2000/svg"
const N = 48
const SOURCE = ["M5 20V6", "M19 20V6", "M3 16h18", "M5 9c4 0 3 5 7 5s3-5 7-5", "M9 13v3", "M15 13v3"]
const ease = (t: number) => (t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2)
const clamp = (t: number) => Math.min(1, Math.max(0, t))
const TIMING: [number, number][] = [[0, 760], [40, 760], [90, 760], [150, 760], [0, 420], [0, 420]]
const TOTAL = 940
const WAVE = 220

function sampleSource(d: string, origin: {x: number; y: number}, k: number) {
  const path = document.createElementNS(SVG, "path")
  path.setAttribute("d", d)
  const length = path.getTotalLength()
  return Array.from({length: N}, (_, i) => {
    const point = path.getPointAtLength(length * i / (N - 1))
    return [origin.x + point.x * k, origin.y + point.y * k]
  })
}

function arc(cx: number, cy: number, r: number, from: number, to: number, steps = 8) {
  return Array.from({length: steps + 1}, (_, i) => {
    const angle = from + (to - from) * i / steps
    return [cx + r * Math.cos(angle), cy + r * Math.sin(angle)]
  })
}

function resample(points: number[][]) {
  const lengths = [0]
  for (let i = 1; i < points.length; i++) {
    lengths.push(lengths[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]))
  }
  const total = lengths[lengths.length - 1] || 1
  let at = 0
  return Array.from({length: N}, (_, i) => {
    const wanted = total * i / (N - 1)
    while (at < points.length - 2 && lengths[at + 1] < wanted) at++
    const span = lengths[at + 1] - lengths[at] || 1
    const f = clamp((wanted - lengths[at]) / span)
    return [points[at][0] + (points[at + 1][0] - points[at][0]) * f, points[at][1] + (points[at + 1][1] - points[at][1]) * f]
  })
}

function targets(rect: {x: number; y: number; width: number; height: number}, r: number) {
  r = Math.min(r, rect.width / 2, rect.height / 2)
  const [L, R, T, B] = [rect.x, rect.x + rect.width, rect.y, rect.y + rect.height]
  const PI = Math.PI
  const left = [[L + r, B], ...arc(L + r, B - r, r, PI / 2, PI), [L, T + r], ...arc(L + r, T + r, r, PI, PI * 1.5), [L + r, T]]
  const right = [[R - r, B], ...arc(R - r, B - r, r, PI / 2, 0), [R, T + r], ...arc(R - r, T + r, r, 0, -PI / 2), [R - r, T]]
  const bottom = [[L + r, B], [R - r, B]]
  const top = [[L + r, T], [R - r, T]]
  const melt = (fraction: number) => Array.from({length: N}, () => [L + rect.width * fraction, T])
  return [resample(left), resample(right), resample(bottom), resample(top), melt(1 / 3), melt(2 / 3)]
}

const toPath = (points: number[][]) => "M" + points.map(([px, py]) => px.toFixed(1) + " " + py.toFixed(1)).join("L")

export async function playBoot(target: HTMLElement) {
  const root = document.documentElement
  const overlay = document.getElementById("boot")
  const done = () => { overlay?.remove(); root.classList.remove("booting") }
  if (!overlay || !target) { done(); return }
  const icon = overlay.querySelector("svg")
  if (!icon) { done(); return }
  const running = icon.getAnimations({subtree: true})
  await Promise.all(running.filter((animation) => {
    const timing = animation.effect?.getComputedTiming()
    return !timing || timing.iterations !== Infinity
  }).map((animation) => animation.finished.catch(() => {})))
  const breath = running.find((animation) => {
    const timing = animation.effect?.getComputedTiming()
    return !!timing && timing.iterations === Infinity
  })
  if (breath) {
    const timing = breath.effect!.getComputedTiming()
    const into = Math.max(0, Number(breath.currentTime ?? 0) - Number(timing.delay))
    const wait = into < Number(timing.duration) ? Number(timing.duration) - into : (Number(timing.duration) - (into % Number(timing.duration))) % Number(timing.duration)
    await new Promise((resolve) => setTimeout(resolve, wait))
  }
  const box = icon.getBoundingClientRect()
  const k = box.width / 24
  const style = getComputedStyle(target)
  const radius = parseFloat(style.borderTopLeftRadius) || 12
  const from = SOURCE.map((d) => sampleSource(d, {x: box.x, y: box.y}, k))
  const aim = () => {
    const {x, y, width, height} = target.getBoundingClientRect()
    const half = (parseFloat(getComputedStyle(target).borderTopWidth) || 0) / 2
    return targets({x: x + half, y: y + half, width: width - half * 2, height: height - half * 2}, radius - half)
  }
  const pathEl = icon.querySelector("path")
  const accent = pathEl ? getComputedStyle(pathEl).stroke : "#91d8c4"

  const live = document.createElementNS(SVG, "svg")
  live.setAttribute("width", String(innerWidth))
  live.setAttribute("height", String(innerHeight))
  live.setAttribute("viewBox", `0 0 ${innerWidth} ${innerHeight}`)
  live.setAttribute("aria-hidden", "true")
  live.dataset.live = ""
  Object.assign(live.style, {position: "absolute", inset: "0", fill: "none", strokeLinecap: "round", strokeLinejoin: "round"})
  const paths = SOURCE.map(() => live.appendChild(document.createElementNS(SVG, "path")))
  for (const path of paths) path.setAttribute("stroke", accent)
  live.style.filter = "drop-shadow(0 0 7px color-mix(in srgb, var(--boot) 55%, transparent))"
  icon.replaceWith(live)
  overlay.classList.add("go")

  return new Promise<void>((resolve) => {
    const started = performance.now()
    const frame = (now: number) => {
      const t = now - started
      const to = aim()
      paths.forEach((path, i) => {
        const [delay, length] = TIMING[i]
        const points = from[i].map(([fx, fy], j) => {
          const p = ease(clamp((t - delay - WAVE * j / (N - 1)) / length))
          return [fx + (to[i][j][0] - fx) * p, fy + (to[i][j][1] - fy) * p]
        })
        const p = ease(clamp((t - delay) / (length + WAVE)))
        path.setAttribute("d", toPath(points))
        path.setAttribute("stroke-width", (.7 * k + (1.5 - .7 * k) * p).toFixed(2))
        path.setAttribute("stroke-opacity", i < 4 ? "1" : String(1 - p))
      })
      overlay.style.background = `color-mix(in srgb, var(--bg) ${100 * (1 - ease(clamp((t - 420) / 520)))}%, transparent)`
      live.style.opacity = String(1 - clamp((t - TOTAL - WAVE) / 280))
      if (t < TOTAL + WAVE + 280) requestAnimationFrame(frame)
      else { done(); resolve() }
    }
    requestAnimationFrame(frame)
  })
}
