/** Money and time helpers. Money is always integer minor units (cents); never floats. */

export function formatMoney(minor: number, currency = "USD"): string {
  return new Intl.NumberFormat("en-US", { style: "currency", currency }).format(minor / 100);
}

/** "24" / "24.5" / "$24.50" -> 2450. Returns null for anything that isn't a valid amount. */
export function parseMoney(input: string): number | null {
  const m = input
    .trim()
    .replace(/^\$/, "")
    .replace(/,/g, "")
    .match(/^(\d{1,7})(?:\.(\d{1,2}))?$/);
  if (!m) return null;
  const cents = (m[2] ?? "").padEnd(2, "0");
  return Number(m[1]) * 100 + Number(cents);
}

/** 2450 -> "24.50" (for editing in an input). */
export function moneyInput(minor: number | null | undefined): string {
  if (minor === null || minor === undefined) return "";
  return `${Math.floor(minor / 100)}.${String(minor % 100).padStart(2, "0")}`;
}

/** "17:00" -> "5:00 PM"; "24:00" -> "midnight". */
export function formatTime(hhmm: string): string {
  if (hhmm === "24:00" || hhmm === "00:00") return "midnight";
  const [h = 0, m = 0] = hhmm.split(":").map(Number);
  const suffix = h < 12 ? "AM" : "PM";
  const hour = h % 12 === 0 ? 12 : h % 12;
  return `${hour}:${String(m).padStart(2, "0")} ${suffix}`;
}

/** "2027-06-02" -> "Wed, Jun 2" without time-zone drift (dates are facility-local). */
export function formatDate(isoDate: string, opts?: Intl.DateTimeFormatOptions): string {
  const [y = 1970, m = 1, d = 1] = isoDate.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-US", {
    timeZone: "UTC",
    weekday: "short",
    month: "short",
    day: "numeric",
    ...opts,
  });
}

/** "2027-06-02T08:00" (facility-local) -> "Wed, Jun 2, 8:00 AM". */
export function formatLocalDateTime(local: string): string {
  const [date = "", time = "00:00"] = local.split("T");
  return `${formatDate(date)}, ${formatTime(time.slice(0, 5))}`;
}

/** Today's date in a time zone as YYYY-MM-DD. */
export function todayIn(timeZone: string, now = new Date()): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone, dateStyle: "short" }).format(now);
}
