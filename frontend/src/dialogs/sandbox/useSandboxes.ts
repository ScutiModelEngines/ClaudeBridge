import {reactive, ref} from "vue"
import type {SshConnections, SshFields, Transport} from "../../api/types"
import {toastError} from "../../ui/toasts"

/** The saved SSH connections and what is being done with each. */
export function useSandboxes(api: Transport) {
  const saved = ref<SshConnections>()
  const working = reactive(new Map<string, string>())
  const status = reactive(new Map<string, string>()) // what the last check of a connection found
  const saving = ref(false)

  async function load() {
    try { saved.value = await api.listSandboxes() } catch (failure) { toastError(failure) }
  }

  async function busy(name: string, label: string, work: () => Promise<void>): Promise<boolean> {
    if (working.has(name)) return false
    working.set(name, label)
    try {
      await work()
      return true
    } catch (failure) {
      status.delete(name)
      toastError(failure)
      return false
    } finally {
      working.delete(name)
    }
  }

  const check = (name: string) => busy(name, "Connecting", async () => {
    const {claude, npm} = await api.checkSandbox(name)
    status.set(name, claude ? `Connected, Claude Code ${claude}`
      : npm ? "Connected. The first use installs Claude Code" : "Connected, but npm is missing there")
  })

  const setUp = (name: string) => busy(name, "Setting up", async () => {
    const {claude} = await api.setUpSandbox(name)
    status.set(name, `Ready, Claude Code ${claude}`)
  })

  const remove = (name: string) => busy(name, "Removing", async () => {
    saved.value = await api.removeSandbox(name)
    status.delete(name)
  })

  const forget = (name: string) => busy(name, "Forgetting", async () => {
    await api.forgetSandbox(name)
    status.set(name, "Server identity forgotten")
  })

  /** Adds a connection, or changes the one called `name`, then checks it. */
  async function save(fields: SshFields, name?: string): Promise<boolean> {
    if (saving.value) return false
    saving.value = true
    try {
      if (name) {
        const {name: _, ...rest} = fields
        saved.value = await api.changeSandbox(name, rest)
      } else saved.value = await api.addSandbox(fields)
    } catch (failure) {
      toastError(failure)
      return false
    } finally {
      saving.value = false
    }
    void check(fields.name)
    return true
  }

  return {saved, working, status, saving, load, check, setUp, remove, forget, save}
}
