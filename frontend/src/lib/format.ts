export function dateOf(value: number | string): Date {
  return new Date(typeof value === "number" ? value * 1000 : value);
}

export const money = (value: number | string | null | undefined): string =>
  value == null ? "—" : "$" + Number(value).toFixed(3);

export const elapsed = (value?: number | null): string => {
  const seconds = Math.max(0, Math.floor(value ?? 0));
  return [Math.floor(seconds / 60), seconds % 60].map((part) => String(part).padStart(2, "0")).join(":");
};

export const shortCount = (count: number): string =>
  count < 1000 ? `${count}` : count < 999_500 ? `${(count / 1000).toFixed(count < 10_000 ? 1 : 0)}k` : `${(count / 1_000_000).toFixed(1)}M`;

// 266 s reads "4m 26s"; the clock time is the browser's own.
export const spoken = (value?: number | null): string => {
  const seconds = Math.max(0, Math.round(value ?? 0));
  const [hours, minutes] = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60];
  return hours ? `${hours}h ${minutes}m` : minutes ? `${minutes}m ${seconds % 60}s` : `${seconds}s`;
};
export const clock = (seconds: number | string): string =>
  dateOf(seconds).toLocaleTimeString(undefined, {hour: "numeric", minute: "2-digit"});

export const shortDate = (seconds: number, now = new Date()): string => {
  const date = dateOf(seconds);
  if (date.toDateString() === now.toDateString()) return clock(seconds);
  const midnight = (day: Date) => new Date(day.getFullYear(), day.getMonth(), day.getDate()).getTime();
  const days = Math.round((midnight(now) - midnight(date)) / 86_400_000);
  if (days > 0 && days < 7) return date.toLocaleDateString(undefined, {weekday: "short"});
  return date.toLocaleDateString(undefined, {month: "short", day: "numeric", year: date.getFullYear() === now.getFullYear() ? undefined : "numeric"});
};
