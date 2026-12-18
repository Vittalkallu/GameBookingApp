import { describe, expect, it } from "vitest";

import { formatDate, formatMoney, formatTime, moneyInput, parseMoney, todayIn } from "./format";

describe("money", () => {
  it("parses dollar strings into integer cents without floating point", () => {
    expect(parseMoney("24")).toBe(2400);
    expect(parseMoney("24.5")).toBe(2450);
    expect(parseMoney("$1,024.05")).toBe(102405);
    expect(parseMoney("0.29")).toBe(29); // 0.29 * 100 is 28.999… in floats
    expect(parseMoney(" 19.99 ")).toBe(1999);
  });

  it("rejects invalid amounts", () => {
    for (const bad of ["", "abc", "-5", "1.234", "1e3", "12.", "99999999"]) {
      expect(parseMoney(bad)).toBeNull();
    }
  });

  it("round-trips through the input format", () => {
    expect(moneyInput(2405)).toBe("24.05");
    expect(moneyInput(null)).toBe("");
    expect(parseMoney(moneyInput(123456))).toBe(123456);
    expect(formatMoney(2450)).toBe("$24.50");
  });
});

describe("time and dates", () => {
  it("formats wall-clock times", () => {
    expect(formatTime("00:30")).toBe("12:30 AM");
    expect(formatTime("12:00")).toBe("12:00 PM");
    expect(formatTime("17:15")).toBe("5:15 PM");
    expect(formatTime("24:00")).toBe("midnight");
  });

  it("formats facility-local dates without shifting the day", () => {
    expect(formatDate("2027-06-02")).toBe("Wed, Jun 2");
  });

  it("computes today in a facility's time zone", () => {
    // 03:00 UTC on Jun 2 is still Jun 1 in Chicago.
    expect(todayIn("America/Chicago", new Date("2027-06-02T03:00:00Z"))).toBe("2027-06-01");
    expect(todayIn("UTC", new Date("2027-06-02T03:00:00Z"))).toBe("2027-06-02");
  });
});
