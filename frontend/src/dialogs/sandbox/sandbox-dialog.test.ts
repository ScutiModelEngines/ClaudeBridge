import {flushPromises, mount} from "@vue/test-utils"
import {beforeAll, expect, test, vi} from "vitest"
import {TransportKey} from "../../store/types"
import {folderName} from "../../thread/recent-chats"
import {chooseSandbox} from "./choose-sandbox"
import SandboxDialog from "./SandboxDialog.vue"

// jsdom has no modal dialogs.
beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true }
  HTMLDialogElement.prototype.close = function () { this.open = false; this.dispatchEvent(new Event("close")) }
})

test("A sandbox is added, set up and chosen, and this computer can be chosen again", async () => {
  let sandboxes: string[] = []
  const api = {
    listSandboxes: async () => ({host: "", port: 29410, sandboxes, detected: [], key: "ssh-ed25519 AAAA claude-bridge"}),
    addSandbox: vi.fn(async ({host, port, sandbox}: {host: string; port: number; sandbox: string}) => ({host, port, detected: [], sandboxes: sandboxes = [sandbox]})),
    setUpSandbox: vi.fn(async () => ({claude: "2.1.348"})),
  }
  const wrapper = mount(SandboxDialog, {attachTo: document.body, global: {provide: {[TransportKey as symbol]: api}}})
  const chosen = chooseSandbox("")
  await flushPromises()
  expect(wrapper.find(".sandbox-key").text()).toContain("ssh-ed25519")
  const [host, , name] = wrapper.findAll("input")
  await host.setValue(" myserver.local ")
  await name.setValue("projects")
  await wrapper.find("form").trigger("submit")
  await flushPromises()
  expect(api.addSandbox).toHaveBeenCalledWith({host: "myserver.local", port: 29410, sandbox: "projects"})
  expect(api.setUpSandbox).toHaveBeenCalledWith("projects")
  expect(wrapper.find(".sandbox-row").text()).toContain("Ready, Claude Code 2.1.348")
  await wrapper.find(".sandbox-row .folder-row").trigger("click")
  expect(await chosen).toBe("forge://projects/workspace")

  const back = chooseSandbox("forge://projects/workspace")
  await flushPromises()
  await wrapper.find(".folder-row").trigger("click")
  expect(await back).toBe("")
  wrapper.unmount()
})

test("A sandbox's own workspace is named after the sandbox", () => {
  expect(["forge://projects/workspace", "forge://projects/workspace/app", "D:\\Work\\App"].map(folderName)).toEqual(["projects", "app", "App"])
})
