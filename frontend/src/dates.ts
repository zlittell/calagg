// Days are plain "YYYY-MM-DD" strings in the household's time zone, so the
// display is right even if the Pi's own clock is set to another zone.

export function dayIn(timeZone: string, now: Date): string {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone, year: "numeric", month: "2-digit", day: "2-digit",
  }).formatToParts(now);
  const get = (type: string) => parts.find((p) => p.type === type)!.value;
  return `${get("year")}-${get("month")}-${get("day")}`;
}

export function addDays(day: string, count: number): string {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + count);
  return date.toISOString().slice(0, 10);
}

export function formatDay(day: string, options: Intl.DateTimeFormatOptions): string {
  return new Intl.DateTimeFormat("en-US", { ...options, timeZone: "UTC" }).format(
    new Date(`${day}T00:00:00Z`),
  );
}

/** "2026-06-05T18:30:00-04:00" -> "6:30p" (short) or "6:30 PM". */
export function formatTime(iso: string, short = false): string {
  const hour = Number(iso.slice(11, 13));
  const minutes = iso.slice(14, 16);
  const clock = `${hour % 12 || 12}${short && minutes === "00" ? "" : `:${minutes}`}`;
  return short ? `${clock}${hour < 12 ? "a" : "p"}` : `${clock} ${hour < 12 ? "AM" : "PM"}`;
}

/** "9 – 9:30 AM", or "11 AM – 1 PM" when it crosses noon. */
export function formatRange(start: string, end: string): string {
  const [from, to] = [start, end].map((iso) => formatTime(iso).replace(":00", ""));
  return from.slice(-2) === to.slice(-2) ? `${from.slice(0, -3)} – ${to}` : `${from} – ${to}`;
}
