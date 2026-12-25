export const API_BASE = import.meta.env.DEV ? "web/api/" : "api/";

export async function request<T>(path: string, method: string = "GET", payload?: unknown): Promise<T> {
  const url = API_BASE + path;
  const headers = new Headers();
  if (method !== "GET") {
    headers.set("X-Bridge-UI", "1");
  }
  if (payload !== undefined) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch(url, {
    method,
    headers,
    body: payload === undefined ? undefined : JSON.stringify(payload)
  });
  if (!response.ok) {
    // The server version: the sign-in has ended.
    if (response.headers.get("x-bridge-sign-in")) location.reload();
    const failure = await response.json().catch(() => null);
    throw Object.assign(new Error(failure?.error?.message || `Request failed (${response.status}).`), {status: response.status});
  }
  if (response.status !== 204) {
    return await response.json() as T;
  }
  return undefined as T;
}