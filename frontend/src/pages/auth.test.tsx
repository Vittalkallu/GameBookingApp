import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createMemoryRouter, RouterProvider } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LoginPage, safeNext } from "./Login";
import { isAdult, SignupPage } from "./Signup";

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderAt(path: string, element: React.ReactNode) {
  const router = createMemoryRouter(
    [
      { path: "/login", element },
      { path: "/signup", element },
      { path: "*", element: <p>Elsewhere</p> },
    ],
    { initialEntries: [path] },
  );
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

describe("helpers", () => {
  it("checks age 18+ including birthdays", () => {
    const today = new Date(2026, 11, 17); // 17 Dec 2026
    expect(isAdult("2008-12-17", today)).toBe(true);
    expect(isAdult("2008-12-18", today)).toBe(false);
    expect(isAdult("", today)).toBe(false);
  });

  it("only allows relative redirects", () => {
    expect(safeNext("/account")).toBe("/account");
    expect(safeNext("//evil.example")).toBe("/");
    expect(safeNext("https://evil.example")).toBe("/");
    expect(safeNext(null)).toBe("/");
  });
});

describe("LoginPage", () => {
  const fetchMock = vi.fn<typeof fetch>();
  beforeEach(() => {
    document.cookie = "cb_csrf=tok.sig; path=/";
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
  });

  it("validates fields before calling the server", async () => {
    fetchMock.mockResolvedValue(json(200, { google: false }));
    renderAt("/login", <LoginPage />);
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByLabelText(/Email/)).toHaveAttribute("aria-invalid", "true");
  });

  it("moves to the two-step code screen when MFA is required", async () => {
    fetchMock.mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : (input as Request).url;
      if (url.includes("/auth/providers")) return json(200, { google: false });
      if (url.includes("/auth/login")) return json(200, { status: "mfa_required", user: null });
      return json(404, {});
    });
    renderAt("/login", <LoginPage />);
    await userEvent.type(screen.getByLabelText(/Email/), "owner@example.com");
    await userEvent.type(screen.getByLabelText(/Password/), "correct-horse-battery");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(
      await screen.findByRole("heading", { name: "Two-step verification" }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/Verification code/)).toHaveFocus();
  });

  it("offers to resend the confirmation email for unverified accounts", async () => {
    fetchMock.mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : (input as Request).url;
      if (url.includes("/auth/providers")) return json(200, { google: false });
      return json(403, {
        error: { code: "email_not_verified", message: "Please confirm your email address first." },
      });
    });
    renderAt("/login", <LoginPage />);
    await userEvent.type(screen.getByLabelText(/Email/), "new@example.com");
    await userEvent.type(screen.getByLabelText(/Password/), "whatever-pass");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("confirm your email");
    expect(screen.getByRole("button", { name: /Resend/ })).toBeInTheDocument();
  });
});

describe("SignupPage", () => {
  const fetchMock = vi.fn<typeof fetch>();
  beforeEach(() => vi.stubGlobal("fetch", fetchMock));
  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
  });

  it("blocks under-18 sign-ups and requires accepting terms", async () => {
    fetchMock.mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : (input as Request).url;
      if (url.includes("/legal")) {
        return json(200, [
          { kind: "terms", version: "v1", title: "Terms", body_md: "", effective_at: "" },
          { kind: "privacy", version: "v1", title: "Privacy", body_md: "", effective_at: "" },
        ]);
      }
      return json(200, { google: false });
    });
    renderAt("/signup", <SignupPage />);
    await userEvent.type(await screen.findByLabelText(/Full name/), "Kid");
    await userEvent.type(screen.getByLabelText(/Email/), "kid@example.com");
    await userEvent.type(screen.getByLabelText(/^Password/), "long-enough-pass");
    const year = new Date().getFullYear() - 10;
    await userEvent.type(screen.getByLabelText(/Date of birth/), `${year}-01-01`);
    await userEvent.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findByText(/at least 18 years old/)).toBeInTheDocument();
    expect(screen.getByText(/must accept the Terms/)).toBeInTheDocument();
    expect(
      fetchMock.mock.calls.some((c) => String((c[0] as Request).url ?? c[0]).includes("/signup")),
    ).toBe(false);
  });
});
