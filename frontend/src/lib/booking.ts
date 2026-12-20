/** Booking helpers shared by the search, facility, checkout and booking pages. */
import type { Schemas } from "@/api/client";

export type PolicyTier = Schemas["PolicyTier"];
export type Slot = Schemas["SlotOut"];
export type SlotStatus = Schemas["SlotStatus"];

/** Plain-language cancellation policy, one line per tier (longest notice first). */
export function policyLines(tiers: PolicyTier[]): string[] {
  if (tiers.length === 0) return ["Cancellations aren't refunded."];
  const sorted = [...tiers].sort((a, b) => b.min_hours_before - a.min_hours_before);
  const lines = sorted.map((t, i) => {
    const refund =
      t.refund_percent === 100
        ? "full refund"
        : t.refund_percent === 0
          ? "no refund"
          : `${t.refund_percent}% refund`;
    const upper = sorted[i - 1]?.min_hours_before;
    const when =
      t.min_hours_before === 0
        ? upper === undefined
          ? "Any time before the start"
          : `Less than ${hours(upper)} before`
        : upper === undefined
          ? `${hours(t.min_hours_before)} or more before`
          : `${hours(t.min_hours_before)} to ${hours(upper)} before`;
    return `${when}: ${refund}`;
  });
  const last = sorted[sorted.length - 1];
  if (last && last.min_hours_before > 0) {
    lines.push(`Less than ${hours(last.min_hours_before)} before: no refund`);
  }
  return lines;
}

function hours(h: number): string {
  if (h % 24 === 0 && h >= 48) return `${h / 24} days`;
  return h === 1 ? "1 hour" : `${h} hours`;
}

export interface Selection {
  courtId: string;
  /** Index of the first selected slot in that court's slot list. */
  start: number;
  count: number;
}

function contiguous(slots: Slot[], a: number, b: number): boolean {
  const first = slots[a];
  const second = slots[b];
  return !!first && !!second && first.end === second.start;
}

/**
 * Toggle a slot in the selection. Selections are 1..max back-to-back open slots on one court:
 * clicking next to the selection extends it, clicking an end shrinks it, clicking elsewhere
 * starts again from that slot.
 */
export function toggleSlot(
  current: Selection | null,
  courtId: string,
  index: number,
  slots: Slot[],
  max: number,
): Selection | null {
  if (slots[index]?.status !== "open") return current;
  if (!current || current.courtId !== courtId) return { courtId, start: index, count: 1 };
  const end = current.start + current.count - 1;
  if (index === current.start && current.count === 1) return null;
  if (index === current.start) return { ...current, start: index + 1, count: current.count - 1 };
  if (index === end) return { ...current, count: current.count - 1 };
  if (index > current.start && index < end) return { courtId, start: index, count: 1 };
  if (current.count < max) {
    if (index === end + 1 && contiguous(slots, end, index)) {
      return { ...current, count: current.count + 1 };
    }
    if (index === current.start - 1 && contiguous(slots, index, current.start)) {
      return { courtId, start: index, count: current.count + 1 };
    }
  }
  return { courtId, start: index, count: 1 };
}

export function isSelected(sel: Selection | null, courtId: string, index: number): boolean {
  return !!sel && sel.courtId === courtId && index >= sel.start && index < sel.start + sel.count;
}

/**
 * Seconds until a hold expires, measured on the server's clock: `serverNow` came with the
 * response that was received at `receivedAt` (client clock), so skew cancels out.
 */
export function holdSecondsLeft(
  expiresAt: string,
  serverNow: string,
  receivedAt: number,
  now: number = Date.now(),
): number {
  const remaining = Date.parse(expiresAt) - Date.parse(serverNow) - (now - receivedAt);
  return Math.max(0, Math.floor(remaining / 1000));
}

/** 305 -> "5:05". */
export function formatCountdown(seconds: number): string {
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  return `${m}:${String(s).padStart(2, "0")}`;
}

export const SLOT_STATUS_LABEL: Record<SlotStatus, string> = {
  open: "Available",
  held: "Being booked",
  booked: "Booked",
  blocked: "Unavailable",
  past: "Past",
};

export const BOOKING_STATUS: Record<Schemas["BookingStatus"], { label: string; tone: string }> = {
  held: { label: "Checkout in progress", tone: "bg-amber-100 text-amber-950" },
  confirmed: { label: "Confirmed", tone: "bg-green-100 text-green-900" },
  cancelled: { label: "Cancelled", tone: "bg-red-100 text-red-900" },
  expired: { label: "Expired", tone: "bg-slate-100 text-slate-800" },
  released: { label: "Released", tone: "bg-slate-100 text-slate-800" },
};

/** Add days to a YYYY-MM-DD date without time-zone drift. */
export function addDays(isoDate: string, days: number): string {
  const [y = 1970, m = 1, d = 1] = isoDate.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + days));
  return dt.toISOString().slice(0, 10);
}
