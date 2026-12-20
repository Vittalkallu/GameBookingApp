import { describe, expect, it } from "vitest";

import {
  addDays,
  formatCountdown,
  holdSecondsLeft,
  policyLines,
  toggleSlot,
  type Slot,
} from "./booking";

function slot(start: string, end: string, status: Slot["status"] = "open"): Slot {
  return {
    start: `2027-06-03T${start}:00Z`,
    end: `2027-06-03T${end}:00Z`,
    start_local: start,
    end_local: end,
    status,
    price_minor: 2000,
    mine: false,
  };
}

describe("policyLines", () => {
  it("describes tiers in plain language", () => {
    expect(
      policyLines([
        { min_hours_before: 2, refund_percent: 50 },
        { min_hours_before: 24, refund_percent: 100 },
      ]),
    ).toEqual([
      "24 hours or more before: full refund",
      "2 hours to 24 hours before: 50% refund",
      "Less than 2 hours before: no refund",
    ]);
    expect(policyLines([])).toEqual(["Cancellations aren't refunded."]);
    expect(policyLines([{ min_hours_before: 0, refund_percent: 100 }])).toEqual([
      "Any time before the start: full refund",
    ]);
    expect(policyLines([{ min_hours_before: 48, refund_percent: 100 }])[0]).toBe(
      "2 days or more before: full refund",
    );
  });
});

describe("toggleSlot", () => {
  const slots = [
    slot("10:00", "11:00"),
    slot("11:00", "12:00"),
    slot("12:00", "13:00"),
    slot("13:00", "14:00"),
    slot("14:00", "15:00", "booked"),
    // A break: 15:00-16:00 isn't open, so 16:00 isn't contiguous with 14:00.
    slot("16:00", "17:00"),
  ];

  it("selects, extends, shrinks and restarts", () => {
    let sel = toggleSlot(null, "c1", 1, slots, 3);
    expect(sel).toEqual({ courtId: "c1", start: 1, count: 1 });
    sel = toggleSlot(sel, "c1", 2, slots, 3);
    expect(sel).toEqual({ courtId: "c1", start: 1, count: 2 });
    sel = toggleSlot(sel, "c1", 0, slots, 3);
    expect(sel).toEqual({ courtId: "c1", start: 0, count: 3 });
    // At the maximum, a further neighbour starts a new selection.
    expect(toggleSlot(sel, "c1", 3, slots, 3)).toEqual({ courtId: "c1", start: 3, count: 1 });
    // Clicking an end shrinks; the last one clears.
    sel = toggleSlot(sel, "c1", 2, slots, 3);
    expect(sel).toEqual({ courtId: "c1", start: 0, count: 2 });
    sel = toggleSlot(sel, "c1", 0, slots, 3);
    expect(sel).toEqual({ courtId: "c1", start: 1, count: 1 });
    expect(toggleSlot(sel, "c1", 1, slots, 3)).toBeNull();
  });

  it("ignores unavailable slots and keeps to one court", () => {
    const sel = { courtId: "c1", start: 3, count: 1 };
    expect(toggleSlot(sel, "c1", 4, slots, 3)).toBe(sel);
    expect(toggleSlot(sel, "c2", 0, slots, 3)).toEqual({ courtId: "c2", start: 0, count: 1 });
    // Not back to back across a gap.
    const gap = [slot("13:00", "14:00"), slot("16:00", "17:00")];
    expect(toggleSlot({ courtId: "c1", start: 0, count: 1 }, "c1", 1, gap, 3)).toEqual({
      courtId: "c1",
      start: 1,
      count: 1,
    });
  });
});

describe("hold countdown", () => {
  it("uses the server clock so client skew doesn't matter", () => {
    // Client clock is 1 hour ahead of the server; 4 s passed since the response.
    const receivedAt = Date.parse("2027-06-01T13:00:00Z");
    const left = holdSecondsLeft(
      "2027-06-01T12:10:00Z",
      "2027-06-01T12:00:00Z",
      receivedAt,
      receivedAt + 4000,
    );
    expect(left).toBe(596);
    expect(formatCountdown(596)).toBe("9:56");
    expect(holdSecondsLeft("2027-06-01T12:00:00Z", "2027-06-01T12:00:05Z", 0, 0)).toBe(0);
  });
});

describe("addDays", () => {
  it("crosses months and DST without drift", () => {
    expect(addDays("2027-01-31", 1)).toBe("2027-02-01");
    expect(addDays("2027-03-14", 1)).toBe("2027-03-15");
    expect(addDays("2027-03-01", -1)).toBe("2027-02-28");
  });
});
