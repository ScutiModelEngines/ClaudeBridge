export function dateOf(value: number | string): Date {
  return new Date(typeof value === "number" ? value * 1000 : value);
}

export const money = (value: number | string | null | undefined): string =>
  value == null ? "—" : "$" + Number(value).toFixed(3);

export const elapsed = (value?: number | null): string => {
  const seconds = Math.max(0, Math.floor(value ?? 0));
  return [Math.floor(seconds / 60), seconds % 60].map((part) => String(part).padStart(2, "0")).join(":");
};

// 266 s reads "4m 26s"; the clock time is the browser's own.
export const spoken = (value?: number | null): string => {
  const seconds = Math.max(0, Math.round(value ?? 0));
  const [hours, minutes] = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60];
  return hours ? `${hours}h ${minutes}m` : minutes ? `${minutes}m ${seconds % 60}s` : `${seconds}s`;
};
export const clock = (seconds: number | string): string =>
  dateOf(seconds).toLocaleTimeString(undefined, {hour: "numeric", minute: "2-digit"});
