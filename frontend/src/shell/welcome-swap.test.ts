import {flushPromises, mount} from "@vue/test-utils"
import {beforeEach, expect, test, vi} from "vitest"
import {defineComponent, h, reactive, ref} from "vue"
import {StoreKey, type Store} from "../store/types"
import {useSidePanel} from "./panel-state"
import {useWelcomeSwap} from "./welcome-swap"

beforeEach(() => {
  localStorage.clear()
  vi.stubGlobal("matchMedia", () => ({matches: false, addEventListener() {}}))
})

async function start() {
  const state = reactive({sessions: [{id: "a"}] as {id: string}[], panelOpen: false})
  const store = {state, actions: {setPanelOpen: (open: boolean) => { state.panelOpen = open }}} as unknown as Store
  let shown = ref(false)
  let panel!: ReturnType<typeof useSidePanel>
  let slid = () => {}
  const finished = new Promise<void>((resolve) => { slid = resolve })
  const wrapper = mount(defineComponent({
    setup() {
      panel = useSidePanel()
      shown = useWelcomeSwap(ref(false), ref("")).shown
      return () => h("div", {class: "workspace"})
    },
  }), {attachTo: document.body, global: {provide: {[StoreKey as symbol]: store}}})
  wrapper.element.getAnimations = () => [{finished}] as unknown as Animation[]
  panel.show(true)
  await flushPromises()
  return {state, wrapper, slid, shown: () => shown.value}
}

test("the start panel waits until the side panel has collapsed", async () => {
  const {state, wrapper, slid, shown} = await start()
  state.sessions = []
  await flushPromises()
  expect([state.panelOpen, shown()]).toEqual([false, false])
  slid()
  await flushPromises()
  expect(shown()).toBe(true)
  wrapper.unmount()
})

test("a session opened while the side panel collapses keeps the chat view", async () => {
  const {state, wrapper, slid, shown} = await start()
  state.sessions = []
  await flushPromises()
  state.sessions = [{id: "b"}]
  slid()
  await flushPromises()
  expect(shown()).toBe(false)
  wrapper.unmount()
})
