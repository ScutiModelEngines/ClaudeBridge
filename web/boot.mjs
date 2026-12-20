// Coming from loading.html the screen starts on the finished bridge icon; its lines then travel into the outline of
// the first thing the user sees (the welcome card, or the message box of a session) and the web UI fades in.
const SVG = "http://www.w3.org/2000/svg";
const N = 48;
// The six lines of the bridge icon (viewBox 24), in the order of TARGETS below.
const SOURCE = ["M5 20V6", "M19 20V6", "M3 16h18", "M5 9c4 0 3 5 7 5s3-5 7-5", "M9 13v3", "M15 13v3"];
const ease = (t) => (t < .5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2);
const clamp = (t) => Math.min(1, Math.max(0, t));
// delay and length in ms: towers first, then the deck and the cable; the hangers melt into the cable.
const TIMING = [[0, 760], [40, 760], [90, 760], [150, 760], [0, 420], [0, 420]];
const TOTAL = 940;
const WAVE = 220; // ms between the first and the last point of a line leaving

function sampleSource(d, origin, k) {
  const path = document.createElementNS(SVG, "path");
  path.setAttribute("d", d);
  const length = path.getTotalLength();
  return Array.from({length: N}, (_, i) => {
    const point = path.getPointAtLength(length * i / (N - 1));
    return [origin.x + point.x * k, origin.y + point.y * k];
  });
}

function arc(cx, cy, r, from, to, steps = 8) {
  return Array.from({length: steps + 1}, (_, i) => {
    const angle = from + (to - from) * i / steps;
    return [cx + r * Math.cos(angle), cy + r * Math.sin(angle)];
  });
}

function resample(points) {
  const lengths = [0];
  for (let i = 1; i < points.length; i++) {
    lengths.push(lengths[i - 1] + Math.hypot(points[i][0] - points[i - 1][0], points[i][1] - points[i - 1][1]));
  }
  const total = lengths.at(-1) || 1;
  let at = 0;
  return Array.from({length: N}, (_, i) => {
    const wanted = total * i / (N - 1);
    while (at < points.length - 2 && lengths[at + 1] < wanted) at++;
    const span = lengths[at + 1] - lengths[at] || 1;
    const f = clamp((wanted - lengths[at]) / span);
    return [points[at][0] + (points[at + 1][0] - points[at][0]) * f, points[at][1] + (points[at + 1][1] - points[at][1]) * f];
  });
}

// Where each bridge line lands on a rounded rectangle: left and right edges (with their corners), bottom, top.
function targets({x, y, width: w, height: h}, r) {
  r = Math.min(r, w / 2, h / 2);
  const [L, R, T, B] = [x, x + w, y, y + h];
  const PI = Math.PI;
  const left = [[L + r, B], ...arc(L + r, B - r, r, PI / 2, PI), [L, T + r], ...arc(L + r, T + r, r, PI, PI * 1.5), [L + r, T]];
  const right = [[R - r, B], ...arc(R - r, B - r, r, PI / 2, 0), [R, T + r], ...arc(R - r, T + r, r, 0, -PI / 2), [R - r, T]];
  const bottom = [[L + r, B], [R - r, B]];
  const top = [[L + r, T], [R - r, T]];
  const melt = (fraction) => Array.from({length: N}, () => [L + w * fraction, T]);
  return [resample(left), resample(right), resample(bottom), resample(top), melt(1 / 3), melt(2 / 3)];
}

const toPath = (points) => "M" + points.map(([px, py]) => px.toFixed(1) + " " + py.toFixed(1)).join("L");

// target: the element whose outline the lines become. Resolves when the overlay is gone.
export async function playBoot(target) {
  const root = document.documentElement;
  const overlay = document.getElementById("boot");
  const done = () => { overlay?.remove(); root.classList.remove("booting"); };
  if (!overlay || !target) return done();
  const icon = overlay.querySelector("svg");
  const running = icon.getAnimations({subtree: true});
  await Promise.all(running.filter((animation) => animation.effect.getComputedTiming().iterations !== Infinity).map((animation) => animation.finished.catch(() => {}))); // the bridge finishes building first
  // The bridge breathes until the first breath is complete; the morph starts on the exhale, when it is at rest.
  const breath = running.find((animation) => animation.effect.getComputedTiming().iterations === Infinity);
  if (breath) {
    const {delay, duration} = breath.effect.getComputedTiming();
    const into = Math.max(0, breath.currentTime - delay);
    const wait = into < duration ? duration - into : (duration - (into % duration)) % duration;
    await new Promise((resolve) => setTimeout(resolve, wait));
  }
  const box = icon.getBoundingClientRect();
  const k = box.width / 24;
  const style = getComputedStyle(target);
  const radius = parseFloat(style.borderTopLeftRadius) || 12;
  const from = SOURCE.map((d) => sampleSource(d, {x: box.x, y: box.y}, k));
  // Read again on every frame: the screen is still settling (models load, bands appear), so a single early read lands off the real sides.
  const aim = () => {
    const {x, y, width, height} = target.getBoundingClientRect();
    const half = (parseFloat(getComputedStyle(target).borderTopWidth) || 0) / 2; // the line sits on the middle of the border
    return targets({x: x + half, y: y + half, width: width - half * 2, height: height - half * 2}, radius - half);
  };
  const accent = getComputedStyle(icon.querySelector("path")).stroke;

  const live = document.createElementNS(SVG, "svg");
  live.setAttribute("width", innerWidth);
  live.setAttribute("height", innerHeight);
  live.setAttribute("viewBox", `0 0 ${innerWidth} ${innerHeight}`);
  live.setAttribute("aria-hidden", "true");
  live.dataset.live = "";
  Object.assign(live.style, {position: "absolute", inset: "0", fill: "none", strokeLinecap: "round", strokeLinejoin: "round"});
  const paths = SOURCE.map(() => live.appendChild(document.createElementNS(SVG, "path")));
  for (const path of paths) path.setAttribute("stroke", accent);
  live.style.filter = "drop-shadow(0 0 7px rgba(145, 216, 196, .55))"; // the glow the bridge rests on
  icon.replaceWith(live);
  overlay.classList.add("go");

  return new Promise((resolve) => {
    const started = performance.now();
    const frame = (now) => {
      const t = now - started;
      const to = aim();
      paths.forEach((path, i) => {
        const [delay, length] = TIMING[i];
        // each point leaves a little after the one before it, so a line peels away like a ribbon instead of sliding as one piece
        const points = from[i].map(([fx, fy], j) => {
          const p = ease(clamp((t - delay - WAVE * j / (N - 1)) / length));
          return [fx + (to[i][j][0] - fx) * p, fy + (to[i][j][1] - fy) * p];
        });
        const p = ease(clamp((t - delay) / (length + WAVE)));
        path.setAttribute("d", toPath(points));
        path.setAttribute("stroke-width", (.7 * k + (1.5 - .7 * k) * p).toFixed(2));
        path.setAttribute("stroke-opacity", i < 4 ? 1 : 1 - p);
      });
      // the dark cover thins out while the lines are on their way, then the lines fade as the real border takes over
      overlay.style.background = `rgba(25, 26, 27, ${1 - ease(clamp((t - 420) / 520))})`;
      live.style.opacity = 1 - clamp((t - TOTAL - WAVE) / 280);
      if (t < TOTAL + WAVE + 280) requestAnimationFrame(frame);
      else { done(); resolve(); }
    };
    requestAnimationFrame(frame);
  });
}
