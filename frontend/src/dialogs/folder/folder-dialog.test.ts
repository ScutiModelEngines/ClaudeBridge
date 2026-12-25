import {flushPromises, mount} from "@vue/test-utils"
import {beforeAll, expect, test, vi} from "vitest"
import {TransportKey} from "../../store/types"
import {chooseFolder} from "./choose-folder"
import FolderDialog from "./FolderDialog.vue"

// jsdom has no modal dialogs.
beforeAll(() => {
  HTMLDialogElement.prototype.showModal = function () { this.open = true }
  HTMLDialogElement.prototype.close = function () { this.open = false; this.dispatchEvent(new Event("close")) }
})

test("Windows answers with a path and no dialog opens", async () => {
  expect(await chooseFolder({pickFolder: async () => ({path: "D:\\Work"})}, "")).toBe("D:\\Work")
})

test("The server's folders are opened, made and chosen in the dialog; closing it chooses nothing", async () => {
  const root = {path: "/projects", parent: null, folders: [{name: "app", path: "/projects/app"}]}
  const pickFolder = vi.fn(async (start: string, name?: string) => {
    const path = name ? `${start}/${name}` : start || "/projects"
    return {path: null, listing: path === "/projects" ? root : {path, parent: "/projects", folders: []}}
  })
  const wrapper = mount(FolderDialog, {attachTo: document.body, global: {provide: {[TransportKey as symbol]: {pickFolder}}}})
  const chosen = chooseFolder({pickFolder}, "")
  await flushPromises()
  await wrapper.find(".folder-row").trigger("click")
  await flushPromises()
  expect(wrapper.find(".folder-path").text()).toBe("/projects/app")
  await wrapper.find("input").setValue(" new ")
  await wrapper.find("form").trigger("submit")
  await flushPromises()
  expect(pickFolder).toHaveBeenLastCalledWith("/projects/app", "new")
  await wrapper.find(".primary").trigger("click")
  expect(await chosen).toBe("/projects/app/new")

  const cancelled = chooseFolder({pickFolder}, "")
  await flushPromises()
  await wrapper.find(".modal-close").trigger("click")
  expect(await cancelled).toBeNull()
  wrapper.unmount()
})
