import {flushPromises, mount} from "@vue/test-utils"
import {beforeAll, expect, test, vi} from "vitest"
import type {SshConnection, SshFields} from "../../api/types"
import {TransportKey} from "../../store/types"
import {folderName} from "../../thread/recent-chats"
import {useDialogs} from "../../ui/dialogs"
import {chooseSandbox} from "./choose-sandbox"
import SandboxDialog from "./SandboxDialog.vue"

// jsdom has no modal dialogs.
beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true }
  HTMLDialogElement.prototype.close = function () { this.open = false; this.dispatchEvent(new Event("close")) }
})

const KEY = "ssh-ed25519 AAAA claude-bridge"

function dialog(connections: SshConnection[] = [], hosts: string[] = []) {
  const answer = () => ({connections, hosts, key: KEY})
  const api = {
    listSandboxes: async () => answer(),
    addSandbox: vi.fn(async (fields: SshFields) => { connections = [...connections, {...fields, forge: fields.folder === "/workspace", detected: false}]; return answer() }),
    changeSandbox: vi.fn(async (_name: string, _fields: Omit<SshFields, "name">) => answer()),
    checkSandbox: vi.fn(async () => ({claude: "2.1.348", npm: true})),
  }
  const wrapper = mount(SandboxDialog, {attachTo: document.body, global: {provide: {[TransportKey as symbol]: api}}})
  const press = async (text: string) => {
    await wrapper.findAll("button").find((each) => each.text() === text)!.trigger("click")
    await flushPromises()
  }
  return {api, wrapper, press}
}

test("A sandbox is added, checked and chosen, and this computer can be chosen again", async () => {
  const {api, wrapper, press} = dialog()
  const chosen = chooseSandbox("")
  await flushPromises()
  await press("Add a connection")
  expect(wrapper.find(".sandbox-key").text()).toContain("ssh-ed25519")
  await wrapper.find("[name=name]").setValue("projects")
  await wrapper.find("[name=host]").setValue(" myserver.local ")
  await wrapper.find("form").trigger("submit")
  await flushPromises()
  expect(api.addSandbox).toHaveBeenCalledWith({name: "projects", host: "myserver.local", port: 29410, user: "projects", folder: "/workspace", alias: ""})
  expect(api.checkSandbox).toHaveBeenCalledWith("projects")
  expect(wrapper.find(".sandbox-row").text()).toContain("Connected, Claude Code 2.1.348")
  await wrapper.find(".sandbox-row .folder-row").trigger("click")
  expect(await chosen).toBe("forge://projects/workspace")

  const back = chooseSandbox("forge://projects/workspace")
  await flushPromises()
  await wrapper.find(".folder-row").trigger("click")
  expect(await back).toBe("")
  wrapper.unmount()
})

test("Another server has its own user and folder, and its settings can change", async () => {
  const {api, wrapper, press} = dialog()
  useDialogs().open("sandbox")
  await flushPromises()
  await press("Add a connection")
  await press("Other server")
  for (const [field, value] of [["name", "lab"], ["host", "lab.local"], ["user", "me"], ["folder", "/home/me/code"]]) {
    await wrapper.find(`[name=${field}]`).setValue(value)
  }
  await wrapper.find("form").trigger("submit")
  await flushPromises()
  const lab = {host: "lab.local", port: 22, user: "me", folder: "/home/me/code", alias: ""}
  expect(api.addSandbox).toHaveBeenCalledWith({name: "lab", ...lab})
  await wrapper.find(".sandbox-row .folder-row").trigger("click") // from the menu a row opens its settings
  await wrapper.find("[name=port]").setValue(2222)
  await wrapper.find("form").trigger("submit")
  await flushPromises()
  expect(api.changeSandbox).toHaveBeenCalledWith("lab", {...lab, port: 2222})
  wrapper.unmount()
})

test("A sandbox's own workspace is named after the sandbox", () => {
  expect(["forge://projects/workspace", "forge://projects/workspace/app", "D:\\Work\\App"].map(folderName)).toEqual(["projects", "app", "App"])
})
