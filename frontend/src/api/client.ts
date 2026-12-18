/**
 * Typed API client (generated types from the backend OpenAPI schema).
 *
 * - Sends cookies (session is in HttpOnly cookies; JS never sees tokens).
 * - Adds the CSRF header to unsafe requests (double-submit cookie).
 * - On 401, refreshes the session once (single-flight) and retries the request.
 */
import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];
export type Me = Schemas["MeOut"];

const API_BASE = "/api/v1";
const CSRF_COOKIE = "cb_csrf";
const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: unknown;

  constructor(status: number, code: string, message: string, details?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.details = details;
  }

  /** Field-level validation messages keyed by field name (from a 422 response). */
  fieldErrors(): Record<string, string> {
    if (this.code !== "validation_error" || !Array.isArray(this.details)) return {};
    const out: Record<string, string> = {};
    for (const d of this.details as { loc?: unknown[]; msg?: string }[]) {
      const field = d.loc?.[d.loc.length - 1];
      if (typeof field === "string" && d.msg && !out[field]) {
        out[field] = d.msg.replace(/^Value error, /, "");
      }
    }
    return out;
  }
}

function readCookie(name: string): string | null {
  const match = document.cookie.split("; ").find((c) => c.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null;
}

let csrfPromise: Promise<string> | null = null;

async function csrfToken(): Promise<string> {
  const existing = readCookie(CSRF_COOKIE);
  if (existing) return existing;
  csrfPromise ??= fetch(`${API_BASE}/auth/csrf`, { credentials: "same-origin" })
    .then((r) => r.json() as Promise<{ csrf_token: string }>)
    .then((b) => b.csrf_token)
    .finally(() => {
      csrfPromise = null;
    });
  return csrfPromise;
}

let refreshPromise: Promise<boolean> | null = null;

/** Refresh the session. Concurrent callers share one request. Resolves false if signed out. */
export function refreshSession(): Promise<boolean> {
  refreshPromise ??= (async () => {
    const headers = { "X-CSRF-Token": await csrfToken() };
    const r = await fetch(`${API_BASE}/auth/refresh`, {
      method: "POST",
      credentials: "same-origin",
      headers,
    });
    // 409: another tab refreshed a moment ago; its new cookies are already ours.
    return r.ok || r.status === 409;
  })().finally(() => {
    refreshPromise = null;
  });
  return refreshPromise;
}

const NO_REFRESH = [
  "/auth/login",
  "/auth/refresh",
  "/auth/logout",
  "/auth/mfa/challenge",
  "/auth/signup",
];

async function apiFetch(input: Request): Promise<Response> {
  const retry = input.clone();
  const send = async (req: Request) => {
    if (UNSAFE.has(req.method)) req.headers.set("X-CSRF-Token", await csrfToken());
    return fetch(req, { credentials: "same-origin" });
  };
  const response = await send(input);
  const path = new URL(input.url).pathname.replace(API_BASE, "");
  if (response.status === 401 && !NO_REFRESH.some((p) => path.startsWith(p))) {
    if (await refreshSession()) return send(retry);
  }
  return response;
}

// Absolute base URL: required by fetch implementations that reject relative Request URLs.
export const api = createClient<paths>({
  baseUrl: new URL(API_BASE, window.location.origin).toString().replace(/\/$/, ""),
  fetch: apiFetch,
});

interface ErrorBody {
  error?: { code?: string; message?: string; details?: unknown };
}

/** Unwrap an openapi-fetch result: return data or throw ApiError. */
export async function unwrap<T>(
  promise: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let result;
  try {
    result = await promise;
  } catch (e) {
    // fetch() rejects with TypeError only for network failures; anything else is a bug.
    if (e instanceof TypeError) {
      throw new ApiError(0, "network_error", "Can't reach CourtBook. Check your connection.");
    }
    throw e;
  }
  const { data, error, response } = result;
  if (response.ok) return data as T;
  const body = (error ?? {}) as ErrorBody;
  throw new ApiError(
    response.status,
    body.error?.code ?? "http_error",
    body.error?.message ?? "Something went wrong. Please try again.",
    body.error?.details,
  );
}

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  return "Something went wrong. Please try again.";
}
