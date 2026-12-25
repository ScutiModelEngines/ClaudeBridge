import {reactive, ref} from "vue"
import type {SandboxFields, Sandboxes, Transport} from "../../api/types"
import {toastError} from "../../ui/toasts"

/** The saved sandboxes and what is being done with each. */
export function useSandboxes(api: Transport) {
  const saved = ref<Sandboxes>()
  const working = reactive(new Set<string>())
  const ready = reactive(new Map<string, string>()) // the Claude Code of a sandbox that was just checked
  const adding = ref(false)

  async function load() {
    try { saved.value = await api.listSandboxes() } catch (failure) { toastError(failure) }
  }

  async function setUp(name: string) {
    if (working.has(name)) return
    working.add(name)
    ready.delete(name)
    try {
      const {claude} = await api.setUpSandbox(name)
      ready.set(name, claude)
    } catch (failure) {
      toastError(failure)
    } finally {
      working.delete(name)
    }
  }

  async function add(fields: SandboxFields): Promise<boolean> {
    adding.value = true
    try {
      saved.value = {...saved.value!, ...await api.addSandbox(fields)}
    } catch (failure) {
      toastError(failure)
      return false
    } finally {
      adding.value = false
    }
    void setUp(fields.sandbox)
    return true
  }

  async function remove(name: string) {
    working.add(name)
    try {
      saved.value = {...saved.value!, ...await api.removeSandbox(name)}
    } catch (failure) {
      toastError(failure)
    } finally {
      working.delete(name)
    }
  }

  return {saved, working, ready, adding, load, setUp, add, remove}
}
