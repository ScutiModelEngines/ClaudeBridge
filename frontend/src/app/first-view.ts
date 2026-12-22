import type {Store} from "../store/types"
import {playBoot} from "../ui/boot"

const frames = (count: number) => new Promise<void>((done) => {
  const step = () => (--count ? requestAnimationFrame(step) : done())
  requestAnimationFrame(step)
})

// Arriving from loading.html: once the first screen is laid out, the bridge lines become its outline.
async function bootIntoView(store: Store, welcome: () => boolean) {
  await frames(3)
  for (let waited = 0; welcome() && !store.state.providers.length && waited < 1500; waited += 50) {
    await new Promise((resolve) => setTimeout(resolve, 50))
  }
  await frames(3)
  // playBoot drops the overlay itself when the target is missing.
  await playBoot(document.querySelector<HTMLElement>(welcome() ? ".welcome-card" : ".composer")!)
}

// Shows the app only once its first real layout exists: no placeholder labels or wrong screen flash first.
export async function revealFirstView(store: Store, welcome: () => boolean) {
  await frames(2)
  document.documentElement.classList.remove("hydrating", "sessions-loading")
  if (document.documentElement.classList.contains("booting")) void bootIntoView(store, welcome)
}
