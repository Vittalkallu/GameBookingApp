import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { MyFacilitiesPage } from "./MyFacilities";
import { describeRule, ruleBody } from "./Pricing";
import { hoursProblem } from "./Schedule";

describe("hoursProblem", () => {
  it("accepts valid and split days", () => {
    expect(hoursProblem([])).toBeNull();
    expect(
      hoursProblem([
        { open: "14:00", close: "22:00" },
        { open: "06:00", close: "12:00" },
      ]),
    ).toBeNull();
    expect(hoursProblem([{ open: "08:00", close: "24:00" }])).toBeNull();
  });

  it("explains what's wrong", () => {
    expect(hoursProblem([{ open: "10:00", close: "09:00" }])).toMatch(/before closing/);
    expect(
      hoursProblem([
        { open: "06:00", close: "12:00" },
        { open: "11:00", close: "13:00" },
      ]),
    ).toMatch(/overlap/);
    expect(hoursProblem([{ open: "06:10", close: "12:00" }])).toMatch(/quarter/);
    expect(hoursProblem([{ open: "", close: "12:00" }])).toMatch(/both/);
  });
});

describe("pricing rule helpers", () => {
  const base = {
    label: "Peak",
    rate: "30",
    court_id: "",
    priority: "0",
    on_date: "",
    day_type: "weekend" as const,
    days_of_week: [0, 1, 2, 3, 4],
    start_time: "17:00",
    end_time: "00:00",
  };

  it("builds a time-window rule; 00:00 as an end means midnight", () => {
    expect(ruleBody({ ...base, kind: "time_window" })).toEqual({
      kind: "time_window",
      label: "Peak",
      rate_minor: 3000,
      court_id: null,
      priority: 0,
      start_time: "17:00",
      end_time: "24:00",
      days_of_week: [0, 1, 2, 3, 4],
    });
  });

  it("drops irrelevant fields for other kinds and validates", () => {
    expect(ruleBody({ ...base, kind: "day_type" })).toEqual({
      kind: "day_type",
      label: "Peak",
      rate_minor: 3000,
      court_id: null,
      priority: 0,
      day_type: "weekend",
    });
    expect(ruleBody({ ...base, kind: "date" })).toBe("Choose a date.");
    expect(ruleBody({ ...base, kind: "day_type", rate: "lots" })).toMatch(/hourly rate/);
    expect(ruleBody({ ...base, kind: "time_window", label: " " })).toMatch(/name/);
  });

  it("describes rules in plain language", () => {
    expect(
      describeRule({
        kind: "time_window",
        on_date: null,
        day_type: null,
        days_of_week: [5, 6],
        start_time: "08:00",
        end_time: "12:00",
      }),
    ).toBe("Sat, Sun, 8:00 AM – 12:00 PM");
    expect(
      describeRule({
        kind: "date",
        on_date: "2027-07-04",
        day_type: null,
        days_of_week: null,
        start_time: null,
        end_time: null,
      }),
    ).toBe("Sun, Jul 4, 2027, all day");
  });
});

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const ME = {
  id: "u1",
  email: "m@example.com",
  full_name: "Morgan",
  date_of_birth: "1990-01-01",
  email_verified: true,
  platform_role: null,
  mfa_enabled: false,
  mfa_enrollment_required: false,
  has_password: true,
  facility_roles: [],
  profile: null,
  pending_legal: [],
  created_at: "2026-12-01T00:00:00Z",
};

describe("MyFacilitiesPage", () => {
  const fetchMock = vi.fn<typeof fetch>();
  beforeEach(() => {
    document.cookie = "cb_csrf=tok.sig; path=/";
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
  });

  function renderPage() {
    const router = createMemoryRouter([{ path: "/manage", element: <MyFacilitiesPage /> }], {
      initialEntries: ["/manage"],
    });
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <RouterProvider router={router} />
      </QueryClientProvider>,
    );
  }

  it("asks for two-step verification before registering", async () => {
    fetchMock.mockImplementation(async (input) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.endsWith("/facilities/mine")) return json(200, []);
      return json(200, ME);
    });
    renderPage();
    expect(await screen.findByText(/don't manage any facilities yet/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Set up two-step verification" })).toHaveAttribute(
      "href",
      "/account/two-step",
    );
    expect(screen.queryByLabelText(/Facility name/)).not.toBeInTheDocument();
  });

  it("lists facilities with status and lets MFA users register", async () => {
    fetchMock.mockImplementation(async (input) => {
      const url = input instanceof Request ? input.url : String(input);
      if (url.endsWith("/facilities/mine")) {
        return json(200, [
          {
            id: "f1",
            name: "Riverside",
            status: "pending_review",
            city: "Austin",
            state: "TX",
            role: "manager",
            court_count: 6,
          },
        ]);
      }
      return json(200, { ...ME, mfa_enabled: true });
    });
    renderPage();
    const link = await screen.findByRole("link", { name: /Riverside/ });
    expect(link).toHaveAttribute("href", "/manage/f1");
    expect(link).toHaveTextContent("Awaiting review");
    expect(link).toHaveTextContent("6 courts");
    expect(await screen.findByLabelText(/Facility name/)).toBeInTheDocument();
  });
});
