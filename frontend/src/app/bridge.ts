import {nextTick, onUnmounted, ref} from "vue"
import {API_BASE} from "../api/http"
import type {Transport} from "../api/types"
import {askConfirm} from "../ui/dialogs"
import {toast} from "../ui/toasts"
import {press} from "../ui/usePress"

export interface BridgeStatus {
  text: string
  // The address that starts a stopped bridge again.
  start?: string
}

const STARTING = "Starting the bridge. If the browser asks, allow it to open the link. This page reloads when the bridge is back."

// The health check names the bridge's process, so a restart too quick to be seen as "down" still counts.
const bridgePid = async (): Promise<number | undefined> => {
  const health = new URL("../../health", new URL(API_BASE, location.href))
  return (await (await fetch(health, {cache: "no-store"})).json()).pid
}

// A bridge restart reloads through the boot splash (index.html reads ?boot=1 and strips it).
function reloadWithSplash() {
  const url = new URL(location.href)
  url.searchParams.set("boot", "1")
  location.replace(url)
}

// Stop, restart and update of the bridge itself. `status` replaces the whole app while the bridge is away.
export function useBridge(transport: Transport) {
  const status = ref<BridgeStatus | null>(null)
  let timer: ReturnType<typeof setTimeout> | undefined
  onUnmounted(() => clearTimeout(timer))

  function show(next: BridgeStatus) {
    const swap = () => { status.value = next; return nextTick() }
    const shown = "startViewTransition" in document && !document.hidden
      ? document.startViewTransition(swap).updateCallbackDone : swap()
    void shown.then(() => document.querySelector<HTMLElement>(".bridge-status button")?.focus())
  }
  function whenNewBridge(old: number | undefined, ready: () => unknown) {
    async function poll() {
      try {
        if (await bridgePid() !== old) return ready()
      } catch { /* not up yet */ }
      timer = setTimeout(poll, 1000)
    }
    timer = setTimeout(poll, 1000)
  }
  function starting() {
    const start = status.value?.start
    if (!start) return
    status.value = {text: STARTING, start}
    location.href = start
  }

  const notice = (title: string, text: string) => askConfirm({title, text, label: "OK", danger: false, run: () => {}})

  async function update(button: HTMLButtonElement) {
    let found: Awaited<ReturnType<Transport["updateStatus"]>> | undefined
    const result = await press(button, async () => { found = await transport.updateStatus() },
      {lazy: true, tip: () => found?.available ? "Update available" : "Up to date", failTip: "Check failed"})
    if (!result) return
    if (!result.ok || !found) {
      return toast("error", "Could not check for an update.", {detail: result.error instanceof Error ? result.error.message : ""})
    }
    if (!found.available) return void notice("ClaudeBridge is up to date", found.message ?? "")
    let old: number | undefined
    const applied = await askConfirm({
      title: "Update ClaudeBridge?",
      text: found.message + " The bridge restarts when no session is working; stop running answers first.",
      label: "Update",
      danger: false,
      run: async () => {
        old = await bridgePid().catch(() => undefined)
        await transport.applyUpdate()
      }
    })
    if (!applied) return
    show({text: "Updating ClaudeBridge. This page reloads when the bridge is back."})
    whenNewBridge(old, async () => {
      const {log} = await transport.updateLog().catch(() => ({log: ""}))
      if (/failed/i.test(log)) status.value = {text: log + " The old version is running again. Reload this page."}
      else reloadWithSplash()
    })
  }

  async function restart() {
    let old: number | undefined
    const done = await askConfirm({
      title: "Restart the bridge?",
      text: "It starts again in the background. Wait for running answers to finish, or stop them first.",
      label: "Restart bridge",
      run: async () => {
        old = await bridgePid().catch(() => undefined)
        await transport.restartBridge()
      }
    })
    if (!done) return
    show({text: "Restarting ClaudeBridge. This page reloads when the bridge is back."})
    whenNewBridge(old, reloadWithSplash)
  }

  // Ends the bridge and every session, as Ctrl+C in its terminal does.
  async function stop() {
    let old: number | undefined
    let start: string | null | undefined
    const done = await askConfirm({
      title: "Stop the bridge?",
      text: "This ends every session here, and the terminal sessions that use the bridge. Wait for running answers to finish, or stop them first.",
      label: "Stop bridge",
      run: async () => {
        old = await bridgePid().catch(() => undefined)
        start = (await transport.stopBridge()).start
      }
    })
    if (!done) return
    if (!start) return show({text: "The bridge is stopped. Start it again with web.bat to use the web UI."})
    show({text: "The bridge is stopped.", start})
    whenNewBridge(old, reloadWithSplash)
  }

  return {status, starting, update, restart, stop}
}
