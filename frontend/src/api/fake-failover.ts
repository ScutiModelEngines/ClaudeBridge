import type { FailoverDestination } from "./types";

/** Demo failover state: off by default, with one approved destination so the form has something to show. */
export const failover: { enabled: boolean; destinations: FailoverDestination[] } = {
  enabled: false,
  destinations: [{ provider: "claude", model: "sonnet" }],
};
