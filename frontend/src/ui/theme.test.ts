import {expect, test, vi} from "vitest"

test("the theme cycles, is saved, and an unknown saved value means system", async () => {
  localStorage.setItem("ccb.theme", "pink")
  const {theme, themeLabel, nextTheme} = await import("./theme")
  expect(theme.value).toBe("system")
  nextTheme()
  expect([document.documentElement.dataset.theme, localStorage.getItem("ccb.theme"), themeLabel.value]).toEqual(["light", "light", "Theme: Light"])
  nextTheme()
  vi.resetModules()
  const again = await import("./theme")
  expect(again.theme.value).toBe("dark")
  again.nextTheme()
  expect(again.theme.value).toBe("system")
})
