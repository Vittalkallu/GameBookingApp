import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { FacilityPublicPage } from "./FacilityPublic";
import { tiersFrom } from "./manage/CancellationPolicy";

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const FACILITY = {
  id: "f1",
  slug: "riverside",
  name: "Riverside Pickleball Club",
  description: "Six courts.",
  phone: null,
  contact_email: null,
  website: null,
  address_line1: "1 River Rd",
  address_line2: null,
  city: "Austin",
  state: "TX",
  postal_code: "78704",
  latitude: null,
  longitude: null,
  amenities: [],
  sports: ["pickleball"],
  photos: [],
  timezone: "America/Chicago",
  currency: "USD",
  courts: [],
  hours: { days: Array.from({ length: 7 }, (_, weekday) => ({ weekday, intervals: [] })) },
  closures: [],
  cancellation_policy: [{ min_hours_before: 24, refund_percent: 100 }],
  today: "2027-06-01",
  last_bookable_date: "2027-07-31",
  hold_minutes: 10,
};

function slot(h: number, status: string, price = 2400) {
  const hh = String(h).padStart(2, "0");
  const next = String(h + 1).padStart(2, "0");
  return {
    start: `2027-06-03T${String(h + 5).padStart(2, "0")}:00:00Z`,
    end: `2027-06-03T${String(h + 6).padStart(2, "0")}:00:00Z`,
    start_local: `${hh}:00`,
    end_local: `${next}:00`,
    status,
    price_minor: price,
    mine: false,
  };
}

const AVAILABILITY = {
  facility_id: "f1",
  date: "2027-06-03",
  timezone: "America/Chicago",
  currency: "USD",
  closed_reason: null,
  hold_minutes: 10,
  max_slots_per_booking: 3,
  courts: [
    {
      court_id: "c1",
      name: "Pickleball 1",
      sport: "pickleball",
      indoor: true,
      slot_minutes: 60,
      slots: [slot(9, "open"), slot(10, "open", 3600), slot(11, "booked"), slot(12, "open")],
    },
  ],
};

describe("FacilityPublicPage slot picker", () => {
  const fetchMock = vi.fn<typeof fetch>();
  beforeEach(() => {
    document.cookie = "cb_csrf=tok.sig; path=/";
    vi.stubGlobal("fetch", fetchMock);
    fetchMock.mockImplementation(async (input) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.includes("/availability")) return json(200, AVAILABILITY);
      if (url.includes("/public/facilities/riverside")) return json(200, FACILITY);
      if (url.endsWith("/me")) return json(401, { error: { code: "unauthorized" } });
      return json(404, {});
    });
  });
  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
  });

  it("selects back-to-back slots, totals them, and asks guests to sign in", async () => {
    const router = createMemoryRouter(
      [
        { path: "/f/:slug", element: <FacilityPublicPage /> },
        { path: "/login", element: <p>Login page</p> },
      ],
      { initialEntries: ["/f/riverside?date=2027-06-03"] },
    );
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
    const court = await screen.findByRole("region", { name: /Pickleball 1/ });
    const nine = within(court).getByRole("button", { name: /9:00 AM/ });
    const ten = within(court).getByRole("button", { name: /10:00 AM/ });
    const booked = within(court).getByRole("button", { name: /11:00 AM/ });
    expect(booked).toBeDisabled();
    expect(booked).toHaveTextContent("Booked");

    const user = userEvent.setup();
    await user.click(nine);
    await user.click(ten);
    expect(nine).toHaveAttribute("aria-pressed", "true");
    expect(ten).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(/9:00 AM – 11:00 AM/)).toBeInTheDocument();
    expect(screen.getByText("$60.00")).toBeInTheDocument();
    expect(screen.getByText(/24 hours or more before: full refund/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Sign in to book" }));
    expect(await screen.findByText("Login page")).toBeInTheDocument();
    expect(router.state.location.search).toBe(
      `?next=${encodeURIComponent("/f/riverside?date=2027-06-03")}`,
    );
  });
});

describe("tiersFrom", () => {
  it("validates and sorts refund tiers", () => {
    expect(
      tiersFrom([
        { hours: "2", percent: "50" },
        { hours: "24", percent: "100" },
      ]),
    ).toEqual([
      { min_hours_before: 24, refund_percent: 100 },
      { min_hours_before: 2, refund_percent: 50 },
    ]);
    expect(tiersFrom([])).toEqual([]);
    expect(tiersFrom([{ hours: "x", percent: "10" }])).toMatch(/Notice/);
    expect(tiersFrom([{ hours: "5", percent: "120" }])).toMatch(/Refunds/);
    expect(
      tiersFrom([
        { hours: "24", percent: "10" },
        { hours: "2", percent: "90" },
      ]),
    ).toMatch(/bigger refund/);
  });
});
