import {expect, test} from "vitest"
import {quotaCountdown} from "./quota-clock"

test("Unix seconds count down and expiry never assumes restored quota", () => {
  const limit = {window_minutes: 300, resets_at: 4600, used_percent: 81}
  expect(quotaCountdown(limit, 1000000)).toMatchObject({remaining: "1h 0m", percent: 81})
  expect(quotaCountdown(limit, 4600000)).toMatchObject({status: "awaiting", percent: null})
  expect(quotaCountdown(limit, 9000000).status).toBe("awaiting")
  expect(quotaCountdown({...limit, resets_at: null}, 0).status).toBe("unknown")
})
