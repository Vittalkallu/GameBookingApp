import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, api, unwrap } from "./client";

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("api client", () => {
  const fetchMock = vi.fn<typeof fetch>();

  beforeEach(() => {
    document.cookie = "cb_csrf=tok.sig; path=/";
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => {
    fetchMock.mockReset();
    vi.unstubAllGlobals();
  });

  it("sends the CSRF header on unsafe requests only", async () => {
    fetchMock.mockResolvedValue(json(200, { message: "ok" }));
    await unwrap(api.POST("/auth/forgot-password", { body: { email: "a@example.com" } }));
    const post = fetchMock.mock.calls[0]?.[0] as Request;
    expect(post.headers.get("X-CSRF-Token")).toBe("tok.sig");

    fetchMock.mockResolvedValue(json(200, []));
    await unwrap(api.GET("/legal"));
    const get = fetchMock.mock.calls[1]?.[0] as Request;
    expect(get.headers.get("X-CSRF-Token")).toBeNull();
  });

  it("refreshes once on 401 and retries", async () => {
    fetchMock
      .mockResolvedValueOnce(json(401, { error: { code: "unauthorized", message: "no" } }))
      .mockResolvedValueOnce(json(200, { message: "refreshed" })) // /auth/refresh
      .mockResolvedValueOnce(json(200, { id: "u1" }));
    const me = await unwrap(api.GET("/me"));
    expect(me).toEqual({ id: "u1" });
    const urls = fetchMock.mock.calls.map((c) =>
      typeof c[0] === "string" ? c[0] : (c[0] as Request).url,
    );
    expect(urls[1]).toContain("/api/v1/auth/refresh");
    expect(urls).toHaveLength(3);
  });

  it("does not try to refresh after a failed login", async () => {
    fetchMock.mockResolvedValue(
      json(401, {
        error: { code: "invalid_credentials", message: "Email or password is incorrect." },
      }),
    );
    await expect(
      unwrap(api.POST("/auth/login", { body: { email: "a@example.com", password: "x" } })),
    ).rejects.toMatchObject({ code: "invalid_credentials", status: 401 });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("maps validation errors to fields", () => {
    const err = new ApiError(422, "validation_error", "Some fields are invalid.", [
      { loc: ["body", "password"], msg: "Value error, This password is too common." },
    ]);
    expect(err.fieldErrors()).toEqual({ password: "This password is too common." });
  });

  it("reports network failures clearly", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(unwrap(api.GET("/legal"))).rejects.toMatchObject({ code: "network_error" });
  });
});
