#!/usr/bin/env python3
"""Smoke-test a running CourtBook deployment end to end, through its public URL.

    python3 scripts/smoke.py http://localhost:8080 --mailpit http://localhost:8026
    python3 scripts/smoke.py https://courtbook-<project>.apps.<cluster> \
        --mailpit https://mail-<project>.apps.<cluster> --mailpit-auth user:pass

Checks: the web app and SPA routes, API health, public search, then (with --mailpit) a full
sign-up -> verification email -> verify -> sign in, which exercises cookies, CSRF, the
Origin check, the reverse proxy and outgoing email together. Creates one throwaway account
(smoke+<random>@example.com). Standard library only, so it runs without the backend venv.
"""

# ruff: noqa: T201, S310  (a CLI that prints; URLs are checked to be http(s) in main)

from __future__ import annotations

import argparse
import base64
import http.cookiejar
import json
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

PASSWORD = "smoke-test-" + secrets.token_urlsafe(12)


class _LocalhostIsSecure(http.cookiejar.DefaultCookiePolicy):
    """Browsers send Secure cookies to http://localhost; Python's cookie jar doesn't."""

    def return_ok_secure(self, cookie: http.cookiejar.Cookie, request: urllib.request.Request) -> bool:
        if urllib.parse.urlparse(request.get_full_url()).hostname in ("localhost", "127.0.0.1"):
            return True
        return bool(super().return_ok_secure(cookie, request))


class Client:
    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar(policy=_LocalhostIsSecure())
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(
        self, method: str, path: str, body: object | None = None, headers: dict[str, str] | None = None
    ) -> tuple[int, dict[str, str], bytes]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Accept", "application/json, text/html")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with self.opener.open(req, timeout=20) as r:
                return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
        except urllib.error.HTTPError as e:
            return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()

    def api(self, method: str, path: str, body: object | None = None) -> tuple[int, object]:
        headers = {}
        if method != "GET":
            headers = {"X-CSRF-Token": self.csrf(), "Origin": self.base}
        status, _, raw = self.request(method, "/api/v1" + path, body, headers)
        try:
            return status, json.loads(raw) if raw else None
        except json.JSONDecodeError:
            return status, raw[:200]

    def csrf(self) -> str:
        status, _, raw = self.request("GET", "/api/v1/auth/csrf")
        check(status == 200, f"GET /auth/csrf -> {status}")
        return str(json.loads(raw)["csrf_token"])


def check(ok: bool, what: str) -> None:
    print(("  ok    " if ok else "  FAIL  ") + what)
    if not ok:
        sys.exit(1)


def mailpit_get(base: str, path: str, auth: str | None) -> object:
    req = urllib.request.Request(base.rstrip("/") + path)
    if auth:
        req.add_header("Authorization", "Basic " + base64.b64encode(auth.encode()).decode())
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def find_verify_url(mailpit: str, auth: str | None, email: str) -> str:
    query = urllib.parse.quote(f'to:"{email}"')
    for _ in range(30):
        found = mailpit_get(mailpit, f"/api/v1/search?query={query}", auth)
        messages = found.get("messages") or []  # type: ignore[union-attr]
        if messages:
            msg = mailpit_get(mailpit, f"/api/v1/message/{messages[0]['ID']}", auth)
            match = re.search(r"https?://\S+/verify-email\?token=\S+", msg["Text"])  # type: ignore[index]
            if match:
                return match.group(0)
        time.sleep(1)
    raise SystemExit("  FAIL  no verification email arrived within 30 s")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base_url")
    ap.add_argument("--mailpit", help="Mailpit base URL; enables the sign-up flow")
    ap.add_argument("--mailpit-auth", help="user:password for a protected Mailpit")
    args = ap.parse_args()
    for url in (args.base_url, args.mailpit):
        if url and urllib.parse.urlparse(url).scheme not in ("http", "https"):
            ap.error(f"not an http(s) URL: {url}")
    c = Client(args.base_url)
    print(f"Smoke test: {c.base}")

    status, headers, body = c.request("GET", "/")
    check(status == 200 and b'<div id="root"' in body, f"GET / -> {status} (app shell)")
    status, _, body = c.request("GET", "/search")
    check(status == 200 and b'<div id="root"' in body, f"GET /search -> {status} (SPA route)")
    if c.base.startswith("https://"):
        check("strict-transport-security" in headers, "HSTS header on the app shell")

    status, ready = c.api("GET", "/health/ready")
    check(status == 200 and ready.get("status") == "ok", f"API ready: {ready}")  # type: ignore[union-attr]
    status, page = c.api("GET", "/public/facilities")
    check(status == 200 and "items" in page, f"public search -> {status}")  # type: ignore[operator]

    if not args.mailpit:
        print("Skipping sign-up (no --mailpit). Basic checks passed.")
        return

    status, legal = c.api("GET", "/legal")
    check(status == 200, f"GET /legal -> {status}")
    version = {d["kind"]: d["version"] for d in legal}  # type: ignore[union-attr]
    email = f"smoke+{secrets.token_hex(4)}@example.com"
    status, _ = c.api(
        "POST",
        "/auth/signup",
        {
            "email": email,
            "password": PASSWORD,
            "full_name": "Smoke Test",
            "date_of_birth": "1990-01-01",
            "accept_terms_version": version["terms"],
            "accept_privacy_version": version["privacy"],
        },
    )
    check(status in (200, 201, 202), f"sign up -> {status}")

    url = find_verify_url(args.mailpit, args.mailpit_auth, email)
    shown = url[: len(c.base) + 14]
    check(url.startswith(c.base + "/"), f"verification link points at the deployment ({shown}…)")
    token = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["token"][0]
    status, _ = c.api("POST", "/auth/verify-email", {"token": token})
    check(status in (200, 204), f"verify email -> {status}")

    status, _ = c.api("POST", "/auth/login", {"email": email, "password": PASSWORD})
    check(status == 200, f"sign in -> {status}")
    status, me = c.api("GET", "/me")
    check(status == 200 and me.get("email_verified") is True, "GET /me as the new user, email verified")  # type: ignore[union-attr]
    print("All smoke checks passed.")


if __name__ == "__main__":
    main()
